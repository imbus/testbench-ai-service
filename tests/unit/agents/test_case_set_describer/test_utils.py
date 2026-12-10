from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

from testbench_ai_service.agents.test_case_set_describer.utils import (
    patch_description_generation_started_for_test_structure_element,
    patch_generated_description_for_test_structure_element,
    patch_previous_description_for_test_structure_element,
)
from testbench_ai_service.models.language import LanguageOption
from testbench_ai_service.models.testbench import SpecificationDetailsForUpdate


class TestPatchDescriptionGenerationStarted:
    """Tests for ``patch_description_generation_started_for_test_structure_element``."""

    @patch(
        "testbench_ai_service.agents.test_case_set_describer.utils.patch_test_structure_element_spec",
        new_callable=AsyncMock,
    )
    @patch("testbench_ai_service.agents.test_case_set_describer.utils.get_translation")
    @patch("testbench_ai_service.utils.time_utils.datetime")
    async def test_patches_spec_with_started_html_and_user_metadata(
        self, mock_datetime, mock_translate, mock_patch_spec
    ):
        mock_datetime.now.return_value = datetime(
            2025, 9, 16, 12, 34, 56, tzinfo=ZoneInfo("Europe/Berlin")
        )
        mock_translate.return_value = "Generation started"
        mock_patch_spec.return_value = "patched_result"
        previous_description = "<p>Old description</p>"

        result = await patch_description_generation_started_for_test_structure_element(
            MagicMock(),
            "PROJ1",
            "SPEC1",
            previous_description,
            LanguageOption.ENGLISH,
            "user123",
        )

        expected_html = (
            "<html><body>2025-09-16 12:34:56 - Generation started"
            "<br/><br/><p>Old description</p></body></html>"
        )
        called_spec: SpecificationDetailsForUpdate = mock_patch_spec.call_args[0][3]
        assert isinstance(called_spec, SpecificationDetailsForUpdate)
        assert called_spec.description.html == expected_html
        assert called_spec.reviewer.optional == "user123"
        assert called_spec.locker.optional == "user123"
        assert called_spec.description.images == []
        assert result == "patched_result"

    @patch(
        "testbench_ai_service.agents.test_case_set_describer.utils.patch_test_structure_element_spec",
        new_callable=AsyncMock,
    )
    @patch("testbench_ai_service.agents.test_case_set_describer.utils.get_translation")
    @patch("testbench_ai_service.utils.time_utils.datetime")
    async def test_empty_previous_description_omits_separator(
        self, mock_datetime, mock_translate, mock_patch_spec
    ):
        mock_datetime.now.return_value = datetime(
            2025, 9, 16, 12, 34, 56, tzinfo=ZoneInfo("Europe/Berlin")
        )
        mock_translate.return_value = "Generation started"
        await patch_description_generation_started_for_test_structure_element(
            MagicMock(),
            "PROJ1",
            "SPEC1",
            "",
            LanguageOption.ENGLISH,
            "user123",
        )
        expected_html = "<html><body>2025-09-16 12:34:56 - Generation started</body></html>"
        called_spec: SpecificationDetailsForUpdate = mock_patch_spec.call_args[0][3]
        assert called_spec.description.html == expected_html


class TestPatchGeneratedDescription:
    """Tests for ``patch_generated_description_for_test_structure_element``."""

    @patch(
        "testbench_ai_service.agents.test_case_set_describer.utils.patch_test_structure_element_spec",
        new_callable=AsyncMock,
    )
    @patch("testbench_ai_service.agents.test_case_set_describer.utils.get_translation")
    @patch("testbench_ai_service.utils.time_utils.datetime")
    async def test_patches_spec_html_with_previous_and_generated_content(
        self, mock_datetime, mock_translate, mock_patch_spec
    ):
        mock_datetime.now.return_value = datetime(
            2025, 9, 16, 12, 34, 56, tzinfo=ZoneInfo("Europe/Berlin")
        )
        mock_translate.return_value = "Result Heading"
        await patch_generated_description_for_test_structure_element(
            MagicMock(),
            "PROJ",
            "SPEC",
            "Line1\nLine2",
            "<p>Old desc</p>",
            LanguageOption.ENGLISH,
            "user123",
        )
        expected_html = (
            "<html><body><p>Old desc</p><br/><br/>"
            "<b>Result Heading - 2025-09-16 12:34:56</b><br/>"
            "Line1<br/>Line2"
            "<div style='padding-top: 5px;'>"
            "<div style='border-top: 1px solid black; width: 218px; font-size: 10px;'>"
            "Result Heading</div></div></body></html>"
        )
        called_spec: SpecificationDetailsForUpdate = mock_patch_spec.call_args[0][3]
        assert called_spec.description.html == expected_html
        assert called_spec.description.images == []
        assert called_spec.reviewer.optional == "user123"
        assert called_spec.locker.optional is None

    @patch(
        "testbench_ai_service.agents.test_case_set_describer.utils.patch_test_structure_element_spec",
        new_callable=AsyncMock,
    )
    @patch(
        "testbench_ai_service.agents.test_case_set_describer.utils.get_translation",
    )
    @patch("testbench_ai_service.utils.time_utils.datetime")
    async def test_empty_previous_description_omits_separator(
        self, mock_datetime, mock_translate, mock_patch_spec
    ):
        mock_datetime.now.return_value = datetime(
            2025, 9, 16, 12, 34, 56, tzinfo=ZoneInfo("Europe/Berlin")
        )
        mock_translate.return_value = "Result Heading"
        await patch_generated_description_for_test_structure_element(
            MagicMock(),
            "PROJ",
            "SPEC",
            "Line1\nLine2",
            "",
            LanguageOption.ENGLISH,
            "user123",
        )
        called_spec: SpecificationDetailsForUpdate = mock_patch_spec.call_args[0][3]
        expected_html = (
            "<html><body><b>Result Heading - 2025-09-16 12:34:56</b><br/>"
            "Line1<br/>Line2"
            "<div style='padding-top: 5px;'>"
            "<div style='border-top: 1px solid black; width: 218px; font-size: 10px;'>"
            "Result Heading</div></div></body></html>"
        )
        assert called_spec.description.html == expected_html

    @patch(
        "testbench_ai_service.agents.test_case_set_describer.utils.patch_test_structure_element_spec",
        new_callable=AsyncMock,
    )
    @patch("testbench_ai_service.agents.test_case_set_describer.utils.get_translation")
    @patch("testbench_ai_service.utils.time_utils.datetime")
    async def test_html_special_characters_in_description_are_escaped(
        self, mock_datetime, mock_translate, mock_patch_spec
    ):
        mock_datetime.now.return_value = datetime(
            2025, 9, 16, 12, 34, 56, tzinfo=ZoneInfo("Europe/Berlin")
        )
        mock_translate.return_value = "Result Heading"
        await patch_generated_description_for_test_structure_element(
            MagicMock(),
            "PROJ",
            "SPEC",
            "<script>alert('xss')</script> & safer",
            "",
            LanguageOption.ENGLISH,
            "user123",
        )
        html = mock_patch_spec.call_args[0][3].description.html
        assert "<script>" not in html
        assert "&lt;script&gt;" in html
        assert "&amp;" in html


class TestPatchPreviousDescription:
    """Tests for ``patch_previous_description_for_test_structure_element``."""

    @patch(
        "testbench_ai_service.agents.test_case_set_describer.utils.patch_test_structure_element_spec",
        new_callable=AsyncMock,
    )
    async def test_restores_previous_description_and_clears_locker(self, mock_patch_spec):
        mock_patch_spec.return_value = "patched_result"
        previous_description = "<p>Old description</p>"

        result = await patch_previous_description_for_test_structure_element(
            MagicMock(),
            "PROJ1",
            "SPEC1",
            previous_description,
            LanguageOption.ENGLISH,
            "user123",
        )

        assert result == "patched_result"
        called_spec: SpecificationDetailsForUpdate = mock_patch_spec.call_args[0][3]
        assert isinstance(called_spec, SpecificationDetailsForUpdate)
        assert "<p>Old description</p>" in called_spec.description.html
        assert called_spec.description.images == []
        assert called_spec.reviewer.optional == "user123"
        assert called_spec.locker.optional is None

    @patch(
        "testbench_ai_service.agents.test_case_set_describer.utils.patch_test_structure_element_spec",
        new_callable=AsyncMock,
    )
    @patch("testbench_ai_service.agents.test_case_set_describer.utils.get_translation")
    @patch("testbench_ai_service.utils.time_utils.datetime")
    async def test_full_html_structure_with_previous_content(
        self, mock_datetime, mock_translate, mock_patch_spec
    ):
        mock_datetime.now.return_value = datetime(
            2025, 9, 16, 12, 34, 56, tzinfo=ZoneInfo("Europe/Berlin")
        )
        mock_translate.side_effect = lambda key, lang: key
        await patch_previous_description_for_test_structure_element(
            MagicMock(),
            "PROJ1",
            "SPEC1",
            "<p>Old desc</p>",
            LanguageOption.ENGLISH,
            "user123",
        )
        expected_html = (
            "<html><body><p>Old desc</p><br/><br/>"
            "<b>test_case_set_describer.run.failed_heading - 2025-09-16 12:34:56</b>"
            "<br/>shared.run.error_message</body></html>"
        )
        called_spec: SpecificationDetailsForUpdate = mock_patch_spec.call_args[0][3]
        assert called_spec.description.html == expected_html

    @patch(
        "testbench_ai_service.agents.test_case_set_describer.utils.patch_test_structure_element_spec",
        new_callable=AsyncMock,
    )
    async def test_empty_previous_description_omits_separator(self, mock_patch_spec):
        await patch_previous_description_for_test_structure_element(
            MagicMock(),
            "PROJ1",
            "SPEC1",
            "",
            LanguageOption.ENGLISH,
            "user123",
        )
        called_spec: SpecificationDetailsForUpdate = mock_patch_spec.call_args[0][3]
        assert "<br/><br/>" not in called_spec.description.html


TEMPLATES_DIR = Path(__file__).resolve().parents[4] / "templates"


class TestKeepLockedOnFinalPatch:
    """The lock held before the run must survive the final patch."""

    @patch(
        "testbench_ai_service.agents.test_case_set_describer.utils.patch_test_structure_element_spec",
        new_callable=AsyncMock,
    )
    async def test_generated_description_keeps_lock_when_locked_before_run(self, mock_patch_spec):
        await patch_generated_description_for_test_structure_element(
            MagicMock(),
            "PROJ1",
            "SPEC1",
            "New description",
            "",
            LanguageOption.ENGLISH,
            "user123",
            TEMPLATES_DIR,
            keep_locked=True,
        )
        called_spec: SpecificationDetailsForUpdate = mock_patch_spec.call_args[0][3]
        assert called_spec.locker.optional == "user123"

    @patch(
        "testbench_ai_service.agents.test_case_set_describer.utils.patch_test_structure_element_spec",
        new_callable=AsyncMock,
    )
    async def test_generated_description_unlocks_by_default(self, mock_patch_spec):
        await patch_generated_description_for_test_structure_element(
            MagicMock(),
            "PROJ1",
            "SPEC1",
            "New description",
            "",
            LanguageOption.ENGLISH,
            "user123",
            TEMPLATES_DIR,
        )
        called_spec: SpecificationDetailsForUpdate = mock_patch_spec.call_args[0][3]
        assert called_spec.locker.optional is None

    @patch(
        "testbench_ai_service.agents.test_case_set_describer.utils.patch_test_structure_element_spec",
        new_callable=AsyncMock,
    )
    async def test_failed_run_keeps_lock_when_locked_before_run(self, mock_patch_spec):
        await patch_previous_description_for_test_structure_element(
            MagicMock(),
            "PROJ1",
            "SPEC1",
            "",
            LanguageOption.ENGLISH,
            "user123",
            TEMPLATES_DIR,
            keep_locked=True,
        )
        called_spec: SpecificationDetailsForUpdate = mock_patch_spec.call_args[0][3]
        assert called_spec.locker.optional == "user123"

    @patch(
        "testbench_ai_service.agents.test_case_set_describer.utils.patch_test_structure_element_spec",
        new_callable=AsyncMock,
    )
    async def test_failed_run_unlocks_by_default(self, mock_patch_spec):
        await patch_previous_description_for_test_structure_element(
            MagicMock(),
            "PROJ1",
            "SPEC1",
            "",
            LanguageOption.ENGLISH,
            "user123",
            TEMPLATES_DIR,
        )
        called_spec: SpecificationDetailsForUpdate = mock_patch_spec.call_args[0][3]
        assert called_spec.locker.optional is None
