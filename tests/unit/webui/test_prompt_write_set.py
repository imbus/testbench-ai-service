import pytest
import yaml
from fastapi import HTTPException

from testbench_ai_service.webui.models import (
    PromptMessageDoc,
    PromptSaveRequest,
    PromptVariantDoc,
)
from testbench_ai_service.webui.prompts import build_write_set
from tests.unit.webui.agent_yaml import agent_yaml

#: The prompt on disk before any save in this file. It must actually reference
#: system.jinja: Task 4 refuses a save that reuses an existing file this
#: prompt did not previously reference (design D9), so a stub that names no
#: variant at all would make every file-backed test below look like an
#: attempt to clobber a file the fixture happens to have written separately.
ON_DISK = """\
name: "x"
default_variant: "A"
default_model: "m"
variants:
  - name: "A"
    messages:
      - role: "system"
        file: "system.jinja"
"""


@pytest.fixture
def prompt(tmp_path):
    agent = tmp_path / "de" / "explainer"
    agent.mkdir(parents=True)
    (agent / "agent.yaml").write_text(agent_yaml(ON_DISK, "explainer"), encoding="utf-8")
    (agent / "system.jinja").write_text("old body", encoding="utf-8")
    return tmp_path


def request_with(messages, default_variant="A"):
    return PromptSaveRequest(
        name="Erklärer",
        default_model="gpt-5.5",
        default_variant=default_variant,
        variants=[PromptVariantDoc(name="A", messages=messages)],
    )


def inline(text):
    return PromptMessageDoc(role="user", source="inline", file=None, content=text)


def external(ref, text):
    return PromptMessageDoc(role="system", source="file", file=ref, content=text)


def test_an_inline_only_save_writes_just_the_yaml(prompt):
    plan = build_write_set(
        request_with([inline("hallo")]), prompt / "de/explainer/agent.yaml", prompt
    )
    assert set(plan.writes) == {prompt / "de/explainer/agent.yaml"}
    parsed = yaml.safe_load(plan.writes[prompt / "de/explainer/agent.yaml"])
    assert parsed["variants"][0]["messages"][0]["text"] == "hallo"


def test_a_save_keeps_the_endpoint_and_class_of_the_file_on_disk(prompt):
    """They are read-only in the console: a save takes them from the file, never
    from the request (ADR 0004)."""
    path = prompt / "de/explainer/agent.yaml"
    path.write_text(
        agent_yaml(ON_DISK, endpoint_path="/own-endpoint", class_path="pkg.mod.OwnAgent"),
        encoding="utf-8",
    )
    plan = build_write_set(request_with([inline("hallo")]), path, prompt)
    parsed = yaml.safe_load(plan.writes[path])
    assert parsed["endpoint_path"] == "/own-endpoint"
    assert parsed["class_path"] == "pkg.mod.OwnAgent"
    assert parsed["name"] == "Erklärer"


def test_endpoint_and_class_sent_with_a_save_are_ignored(prompt):
    """``PromptSaveRequest`` has no such fields, so a client sending them cannot
    move the agent's endpoint or swap its class through the editor."""
    path = prompt / "de/explainer/agent.yaml"
    request = PromptSaveRequest.model_validate(
        {
            **request_with([inline("hallo")]).model_dump(),
            "endpoint_path": "/hijacked",
            "class_path": "evil.module.Agent",
        }
    )
    parsed = yaml.safe_load(build_write_set(request, path, prompt).writes[path])
    assert parsed["endpoint_path"] == "/explainer"
    assert parsed["class_path"] != "evil.module.Agent"


def test_a_file_message_writes_the_template_too(prompt):
    path = prompt / "de/explainer/agent.yaml"
    plan = build_write_set(request_with([external("system.jinja", "new body")]), path, prompt)
    assert plan.writes[prompt / "de/explainer/system.jinja"] == "new body"
    parsed = yaml.safe_load(plan.writes[path])
    assert parsed["variants"][0]["messages"][0]["file"] == "system.jinja"
    assert "text" not in parsed["variants"][0]["messages"][0]


def test_the_yaml_carries_the_schema_header(prompt):
    (prompt / "agent.schema.json").write_text("{}", encoding="utf-8")
    path = prompt / "de/explainer/agent.yaml"
    plan = build_write_set(request_with([inline("x")]), path, prompt)
    assert plan.writes[path].startswith("# yaml-language-server: $schema=../../agent.schema.json")


def test_a_default_variant_naming_nothing_is_refused(prompt):
    with pytest.raises(HTTPException) as e:
        build_write_set(
            request_with([inline("x")], default_variant="Absent"),
            prompt / "de/explainer/agent.yaml",
            prompt,
        )
    assert e.value.status_code == 422


def test_a_document_that_is_not_a_valid_prompt_is_refused(prompt):
    request = PromptSaveRequest(name="x", default_model="m", default_variant="A", variants=[])
    with pytest.raises(HTTPException) as e:
        build_write_set(request, prompt / "de/explainer/agent.yaml", prompt)
    assert e.value.status_code == 422


def test_a_file_message_pointing_at_a_missing_file_is_created(prompt):
    """4b (this task, design D7) creates it instead: see test_prompt_delete.py
    for the full creation/deletion contract. 4a's "never creates a file" no
    longer holds -- creation is now confined to one path segment in the
    prompt's own directory rather than refused outright.
    """
    path = prompt / "de/explainer/agent.yaml"
    plan = build_write_set(request_with([external("absent.jinja", "body")]), path, prompt)
    target = prompt / "de/explainer/absent.jinja"
    assert plan.writes[target] == "body"
    assert target in plan.creates


def test_a_file_message_escaping_prompts_dir_is_refused(prompt):
    with pytest.raises(HTTPException) as e:
        build_write_set(
            request_with([external("../../../evil.jinja", "body")]),
            prompt / "de/explainer/agent.yaml",
            prompt,
        )
    assert e.value.status_code == 400


def test_nothing_is_written_to_disk_by_building_the_set(prompt):
    build_write_set(
        request_with([external("system.jinja", "new body")]),
        prompt / "de/explainer/agent.yaml",
        prompt,
    )
    assert (prompt / "de/explainer/system.jinja").read_text(encoding="utf-8") == "old body"


def test_two_messages_giving_different_content_for_the_same_file_are_refused(prompt):
    request = PromptSaveRequest(
        name="Erklärer",
        default_model="gpt-5.5",
        default_variant="A",
        variants=[
            PromptVariantDoc(
                name="A",
                messages=[external("system.jinja", "FIRST"), inline("x")],
            ),
            PromptVariantDoc(
                name="B",
                messages=[external("system.jinja", "SECOND")],
            ),
        ],
    )
    with pytest.raises(HTTPException) as e:
        build_write_set(request, prompt / "de/explainer/agent.yaml", prompt)
    assert e.value.status_code == 409


def test_two_messages_sharing_the_same_file_with_identical_content_is_fine(prompt):
    request = PromptSaveRequest(
        name="Erklärer",
        default_model="gpt-5.5",
        default_variant="A",
        variants=[
            PromptVariantDoc(
                name="A",
                messages=[external("system.jinja", "same body")],
            ),
            PromptVariantDoc(
                name="B",
                messages=[external("system.jinja", "same body")],
            ),
        ],
    )
    plan = build_write_set(request, prompt / "de/explainer/agent.yaml", prompt)
    matching = [p for p in plan.writes if p == prompt / "de/explainer/system.jinja"]
    assert matching == [prompt / "de/explainer/system.jinja"]
    assert plan.writes[prompt / "de/explainer/system.jinja"] == "same body"


def test_a_variant_with_no_messages_is_refused(prompt):
    request = PromptSaveRequest(
        name="Erklärer",
        default_model="gpt-5.5",
        default_variant="A",
        variants=[PromptVariantDoc(name="A", messages=[])],
    )
    with pytest.raises(HTTPException) as e:
        build_write_set(request, prompt / "de/explainer/agent.yaml", prompt)
    assert e.value.status_code == 422
    assert "A" in str(e.value.detail)


def test_an_unreadable_file_message_is_refused_rather_than_truncating_it(prompt):
    """C1: ``readable: false`` means the body is a placeholder, not the file.

    ``_message_doc`` answers ``content="", readable=False`` for a template it
    could not decode -- a legacy latin-1 file, say. Writing that back would
    leave the real file at zero bytes, silently, even for a save that only
    touched the prompt's name.
    """
    latin1 = prompt / "de/explainer/system.jinja"
    latin1.write_bytes("Du bist Prüfer".encode("latin-1"))
    message = PromptMessageDoc(
        role="system", source="file", file="system.jinja", content="", readable=False
    )
    with pytest.raises(HTTPException) as e:
        build_write_set(request_with([message]), prompt / "de/explainer/agent.yaml", prompt)
    assert e.value.status_code == 409
    assert "system.jinja" in str(e.value.detail)
    # Names what to do next, the way _refuse_orphaned_variants does.
    assert "Repair the file on disk" in str(e.value.detail)
    assert latin1.read_bytes() == "Du bist Prüfer".encode("latin-1")


def test_an_unchanged_template_is_left_out_of_the_write_set(prompt):
    """I4: no change detection meant every referenced template was rewritten."""
    path = prompt / "de/explainer/agent.yaml"
    plan = build_write_set(request_with([external("system.jinja", "old body")]), path, prompt)
    assert prompt / "de/explainer/system.jinja" not in plan.writes
    # The YAML itself did change, so it is still written.
    assert path in plan.writes


def test_an_untouched_crlf_template_is_not_rewritten_to_lf(prompt):
    """I4: the document loads a CRLF file as LF, so bytes alone are not enough."""
    template = prompt / "de/explainer/system.jinja"
    template.write_bytes(b"line one\r\nline two\r\n")
    plan = build_write_set(
        request_with([external("system.jinja", "line one\nline two\n")]),
        prompt / "de/explainer/agent.yaml",
        prompt,
    )
    assert template not in plan.writes


def test_a_changed_crlf_template_is_still_written(prompt):
    template = prompt / "de/explainer/system.jinja"
    template.write_bytes(b"line one\r\nline two\r\n")
    plan = build_write_set(
        request_with([external("system.jinja", "line one\nline three\n")]),
        prompt / "de/explainer/agent.yaml",
        prompt,
    )
    assert plan.writes[template] == "line one\nline three\n"


def test_an_unchanged_yaml_is_left_out_of_the_write_set(prompt):
    """A save that changes nothing at all writes nothing at all."""
    path = prompt / "de/explainer/agent.yaml"
    request = request_with([inline("hallo")])
    first = build_write_set(request, path, prompt)
    path.write_text(first.writes[path], encoding="utf-8", newline="")
    assert build_write_set(request, path, prompt).writes == {}


def test_an_inline_message_with_invalid_jinja_is_refused(prompt):
    with pytest.raises(HTTPException) as e:
        build_write_set(
            request_with([inline("fine"), inline("line one\n{% if vars.tone %}formal")]),
            prompt / "de/explainer/agent.yaml",
            prompt,
        )
    assert e.value.status_code == 422
    # Names where, not just that: the variant, the 1-based message, the line.
    assert e.value.detail.startswith("Invalid Jinja in variant 'A', message 2, line 2: ")
    assert "endif" in e.value.detail


def test_a_file_message_with_invalid_jinja_is_refused_naming_the_file(prompt):
    with pytest.raises(HTTPException) as e:
        build_write_set(
            request_with([external("system.jinja", "Hello {{ agent.defect }")]),
            prompt / "de/explainer/agent.yaml",
            prompt,
        )
    assert e.value.status_code == 422
    assert e.value.detail.startswith(
        "Invalid Jinja in variant 'A', message 1 (system.jinja), line 1: "
    )


def test_invalid_jinja_in_a_variant_other_than_the_default_is_refused(prompt):
    request = PromptSaveRequest(
        name="Erklärer",
        default_model="gpt-5.5",
        default_variant="A",
        variants=[
            PromptVariantDoc(name="A", messages=[inline("fine")]),
            PromptVariantDoc(name="B", messages=[inline("{{ }}")]),
        ],
    )
    with pytest.raises(HTTPException) as e:
        build_write_set(request, prompt / "de/explainer/agent.yaml", prompt)
    assert e.value.status_code == 422
    assert "variant 'B', message 1" in e.value.detail


def test_valid_jinja_and_plain_braces_are_saved(prompt):
    # Only syntax is checked: an unknown variable or single braces are fine.
    plan = build_write_set(
        request_with([inline("Use { and } with {{ agent.missing }}{% if x %}y{% endif %}")]),
        prompt / "de/explainer/agent.yaml",
        prompt,
    )
    assert prompt / "de/explainer/agent.yaml" in plan.writes


STEPS_ON_DISK = """\
name: "x"
default_variant: "A"
default_model: "m"
variants:
  - name: "A"
    messages: []
    steps:
      - name: "aspects"
        messages:
          - role: "system"
            file: "aspects_system.jinja"
"""


@pytest.fixture
def steps_prompt(tmp_path):
    agent = tmp_path / "de" / "coverage"
    agent.mkdir(parents=True)
    (agent / "agent.yaml").write_text(agent_yaml(STEPS_ON_DISK, "coverage"), encoding="utf-8")
    (agent / "aspects_system.jinja").write_text("split it", encoding="utf-8")
    return tmp_path


def _steps_request(variant_name="A"):
    return PromptSaveRequest(
        name="Coverage renamed",
        default_model="m",
        default_variant=variant_name,
        variants=[PromptVariantDoc(name=variant_name, messages=[])],
    )


def test_a_variant_sent_without_steps_or_messages_is_refused(steps_prompt):
    """The request is the whole document: steps it leaves out are not kept from disk."""
    path = steps_prompt / "de/coverage/agent.yaml"

    with pytest.raises(HTTPException) as caught:
        build_write_set(_steps_request(), path, steps_prompt)

    assert caught.value.status_code == 422


def test_renaming_a_step_variant_is_refused_instead_of_dropping_its_steps(steps_prompt):
    path = steps_prompt / "de/coverage/agent.yaml"

    with pytest.raises(HTTPException) as caught:
        build_write_set(_steps_request("B"), path, steps_prompt)

    assert caught.value.status_code == 422


def _edited_steps_request(*step_messages):
    return PromptSaveRequest(
        name="x",
        default_model="m",
        default_variant="A",
        variants=[PromptVariantDoc(name="A", messages=[], steps={"aspects": list(step_messages)})],
    )


def test_a_save_writes_an_edited_step_template(steps_prompt):
    path = steps_prompt / "de/coverage/agent.yaml"
    template = steps_prompt / "de/coverage/aspects_system.jinja"

    plan = build_write_set(
        _edited_steps_request(external("aspects_system.jinja", "split it better")),
        path,
        steps_prompt,
    )

    assert plan.writes[template] == "split it better"
    assert template not in plan.deletes
    parsed = yaml.safe_load(plan.writes[path])
    assert parsed["variants"][0]["steps"] == [
        {"name": "aspects", "messages": [{"role": "system", "file": "aspects_system.jinja"}]}
    ]


def _user(content):
    return PromptMessageDoc(role="user", source="inline", file=None, content=content)


def _chain_request(steps, step_models=None):
    return PromptSaveRequest(
        name="x",
        default_model="m",
        default_variant="A",
        variants=[
            PromptVariantDoc(name="A", messages=[], steps=steps, step_models=step_models or {})
        ],
    )


def test_a_save_writes_the_steps_in_the_order_sent_with_their_models(steps_prompt):
    """The order the console sends is the run order of the chain."""
    path = steps_prompt / "de/coverage/agent.yaml"
    request = _chain_request(
        {"zeta": [_user("first")], "alpha": [_user("{{ steps.zeta }}")]},
        {"zeta": "cheap-m"},
    )

    plan = build_write_set(request, path, steps_prompt)

    assert yaml.safe_load(plan.writes[path])["variants"][0]["steps"] == [
        {"name": "zeta", "model": "cheap-m", "messages": [{"role": "user", "text": "first"}]},
        {"name": "alpha", "messages": [{"role": "user", "text": "{{ steps.zeta }}"}]},
    ]


def test_a_save_keeps_a_steps_tools_and_adds_none_to_the_others(steps_prompt):
    """Tools are set in agent.yaml; the console keeps them through a save (ADR 0006)."""
    path = steps_prompt / "de/coverage/agent.yaml"
    request = _chain_request({"gather": [_user("look")], "answer": [_user("{{ steps.gather }}")]})
    request.variants[0].step_tools = {"gather": ["read_requirement"]}

    plan = build_write_set(request, path, steps_prompt)

    gather, answer = yaml.safe_load(plan.writes[path])["variants"][0]["steps"]
    assert gather["tools"] == ["read_requirement"]
    assert "tools" not in answer


def test_a_step_reading_a_later_step_is_refused(steps_prompt):
    request = _chain_request({"first": [_user("{{ steps.later }}")], "later": [_user("x")]})

    with pytest.raises(HTTPException) as caught:
        build_write_set(request, steps_prompt / "de/coverage/agent.yaml", steps_prompt)

    assert caught.value.status_code == 422
    assert "steps.later" in caught.value.detail


def test_a_save_writes_an_inline_step_message_and_its_role(steps_prompt):
    path = steps_prompt / "de/coverage/agent.yaml"
    message = PromptMessageDoc(role="user", source="inline", file=None, content="{{ agent.x }}")

    plan = build_write_set(_edited_steps_request(message), path, steps_prompt)

    parsed = yaml.safe_load(plan.writes[path])
    assert parsed["variants"][0]["steps"] == [
        {"name": "aspects", "messages": [{"role": "user", "text": "{{ agent.x }}"}]}
    ]
    # The step no longer references the file, and nothing else does.
    assert steps_prompt / "de/coverage/aspects_system.jinja" in plan.deletes


def test_invalid_jinja_in_a_step_is_refused(steps_prompt):
    with pytest.raises(HTTPException) as caught:
        build_write_set(
            _edited_steps_request(external("aspects_system.jinja", "{% if %}")),
            steps_prompt / "de/coverage/agent.yaml",
            steps_prompt,
        )

    assert caught.value.status_code == 422
    assert "step 'aspects'" in caught.value.detail


def test_an_unreadable_step_template_is_never_overwritten(steps_prompt):
    message = PromptMessageDoc(
        role="system", source="file", file="aspects_system.jinja", content="", readable=False
    )

    with pytest.raises(HTTPException) as caught:
        build_write_set(
            _edited_steps_request(message), steps_prompt / "de/coverage/agent.yaml", steps_prompt
        )

    assert caught.value.status_code == 409
