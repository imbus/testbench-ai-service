"""Reading a test idea's description into blocks, and formatting them as the set description."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest

import testbench_ai_service
from testbench_ai_service.agents.generate_test_ideas.description import (
    PARAMETER_COLORS,
    Block,
    ListItem,
    Segment,
    description_blocks,
    parameter_colors,
)
from testbench_ai_service.agents.generate_test_ideas.model import TestIdea
from testbench_ai_service.agents.generate_test_ideas.utils import (
    WriteTarget,
    render_test_case_set_description,
)
from testbench_ai_service.models.language import LanguageOption
from testbench_ai_service.utils.i18n import load_translations

BROWSER, LANGUAGE = PARAMETER_COLORS[0], PARAMETER_COLORS[1]
NO_MARGIN = "style='margin-top: 0; margin-bottom: 0;'"

LOGIN = """It should be checked whether the login looks correct.

Preconditions
TestBench Server is started.

Steps
Start <browser>
Go to https://<host>:<port>/<language>

Checks
A dialog in the <language> appears:
- dialog title
- labels:
  - "Username"
  - "Password"
- button: "Sign in"

Test Cases
1. <browser>: Chrome <language>: german
2. <browser>: Firefox <language>: english"""


def _text(block: Block) -> str:
    return "".join(segment.text for segment in block.segments)


class TestDescriptionBlocks:
    def test_reads_the_sections_of_the_default_template(self):
        blocks = description_blocks(LOGIN)

        assert [(block.kind, _text(block)) for block in blocks] == [
            ("line", "It should be checked whether the login looks correct."),
            ("gap", ""),
            ("heading", "Preconditions"),
            ("line", "TestBench Server is started."),
            ("gap", ""),
            ("heading", "Steps"),
            ("line", "Start <browser>"),
            ("line", "Go to https://<host>:<port>/<language>"),
            ("gap", ""),
            ("heading", "Checks"),
            ("line", "A dialog in the <language> appears:"),
            ("list", ""),
            ("gap", ""),
            ("heading", "Test Cases"),
            ("line", "1. <browser>: Chrome <language>: german"),
            ("line", "2. <browser>: Firefox <language>: english"),
        ]

    def test_nests_list_items_by_their_indentation(self):
        (block,) = [block for block in description_blocks(LOGIN) if block.kind == "list"]

        assert block.items == [
            ListItem([Segment("dialog title")]),
            ListItem(
                [Segment("labels:")],
                [ListItem([Segment('"Username"')]), ListItem([Segment('"Password"')])],
            ),
            ListItem([Segment('button: "Sign in"')]),
        ]

    def test_marks_only_names_that_get_values_as_parameters(self):
        steps = [_text(b) for b in description_blocks(LOGIN)].index(
            "Go to https://<host>:<port>/<language>"
        )

        assert description_blocks(LOGIN)[steps].segments == [
            Segment("Go to https://<host>:<port>/"),
            Segment("<language>", LANGUAGE),
        ]

    def test_gives_each_parameter_its_colour_in_order_of_its_first_value(self):
        assert parameter_colors(LOGIN) == {"<browser>": BROWSER, "<language>": LANGUAGE}

    def test_a_description_without_test_cases_has_no_parameters(self):
        (block,) = description_blocks("Open <page>.")

        assert block.segments == [Segment("Open <page>.")]

    @pytest.mark.parametrize(
        "line",
        ["The system is ready.", "1. Open the page", "- an item", "Ends with a colon:"],
    )
    def test_a_line_that_ends_a_sentence_or_counts_is_no_heading(self, line):
        blocks = description_blocks(f"Intro.\n\n{line}\nbelow")

        assert blocks[2].kind != "heading"

    def test_a_short_line_without_text_below_is_no_heading(self):
        assert description_blocks("Intro.\n\nCovers: ER_1")[-1].kind == "line"

    def test_drops_gaps_at_the_ends_repeated_and_before_a_list(self):
        blocks = description_blocks("\n\nIntro\n\n\n\nsecond\n\n- item\n\nend\n\n")

        assert [block.kind for block in blocks] == ["line", "gap", "line", "list", "gap", "line"]

    def test_a_blank_line_between_list_items_keeps_one_list(self):
        blocks = description_blocks("Checks\n- one\n\n- two")

        assert [block.kind for block in blocks] == ["heading", "list"]
        assert len(blocks[1].items) == 2


@pytest.fixture
def target():
    def make(language: LanguageOption) -> WriteTarget:
        return WriteTarget(
            conn=MagicMock(),
            project_key="1",
            tov_key="1",
            user_key="u",
            language=language,
            templates_dir=Path(testbench_ai_service.__file__).parent / "templates",
            agent_key="generate_test_ideas",
        )

    return make


class TestRenderTestCaseSetDescription:
    @pytest.mark.parametrize("language", list(LanguageOption))
    def test_formats_headings_lists_and_parameters(self, target, language):
        idea = TestIdea.model_construct(title="Login", description=LOGIN, covered_requirements=[])

        html = render_test_case_set_description(idea, target(language))

        assert html.startswith("<html>")
        assert html.rstrip().endswith("</html>")
        assert "<b>Preconditions</b><br/>" in html
        assert (
            f"<ul {NO_MARGIN}><li>dialog title</li><li>labels:<ul {NO_MARGIN}>"
            "<li>&#34;Username&#34;</li><li>&#34;Password&#34;</li></ul></li>"
        ) in html
        assert (
            f"Start <b><i><span style='color: {BROWSER};'>&lt;browser&gt;</span></i></b><br/>"
        ) in html
        assert "https://&lt;host&gt;:&lt;port&gt;/" in html
        assert "white-space: pre-wrap" not in html

    def test_escapes_every_text_of_the_model(self, target):
        idea = TestIdea.model_construct(
            title="x",
            description="<script>alert(1)</script> & co\n\n- <img src=x>\n\n1. <a>: <b>",
            covered_requirements=[],
        )

        html = render_test_case_set_description(idea, target(LanguageOption.ENGLISH))

        assert "<script>" not in html
        assert "<img" not in html
        assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; co" in html
        assert "<li>&lt;img src=x&gt;</li>" in html

    def test_names_the_covered_requirements_after_a_gap(self, target):
        load_translations()
        idea = TestIdea.model_construct(
            title="x", description="Open the page.", covered_requirements=["ER_1", "ER_2"]
        )

        html = render_test_case_set_description(idea, target(LanguageOption.ENGLISH))

        assert "Open the page.<br/><br/>Covers: ER_1, ER_2<div" in html

    def test_puts_no_line_break_before_a_list_or_the_end(self, target):
        """TestBench's editor shows a <br/> right before a block as an empty line."""
        idea = TestIdea.model_construct(
            title="x", description="- first\n\nChecks\n- one\n\nlast", covered_requirements=[]
        )

        html = render_test_case_set_description(idea, target(LanguageOption.ENGLISH))

        assert "</b><ul" in html
        assert "<b>Checks</b><ul" in html
        assert "</ul><br/><b>Checks</b>" in html
        assert "last<div" in html
        assert "<br/><ul" not in html
