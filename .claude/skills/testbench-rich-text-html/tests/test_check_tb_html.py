import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from check_tb_html import check

GOOD = (
    "<html><body><b>AI Review - 2026-12-23</b><br/>Line &amp; <i>two</i>"
    "<ul style='margin-top: 0; margin-bottom: 0;'><li>first</li>"
    "<li><b><i><span style='color: #0b6e4f;'>param</span></i></b></li></ul>"
    "<div style='padding-top: 5px;'><div style='border-top: 1px solid black; width: 218px; "
    "font-size: 10px;'>AI-generated responses may be inaccurate.</div></div></body></html>"
)


def levels(html: str) -> list[str]:
    return [finding.level for finding in check(html)]


def test_verified_pattern_is_clean() -> None:
    assert check(GOOD) == []


@pytest.mark.parametrize(
    "html",
    [
        "<b>fragment</b>",
        "<html><body>a<br/><ul style='margin-top: 0; margin-bottom: 0;'><li>x</li></ul></body></html>",
        "<html><body>a<br/>\n  <div>x</div></body></html>",
        "<html><body>done \u2705</body></html>",
        "<html><body>rocket \U0001f680</body></html>",
        "<html><body><font face='Arial'>x</font></body></html>",
        "<html><body><span onclick='x()'>x</span></body></html>",
        "<html><body><script>x()</script></body></html>",
    ],
)
def test_errors(html: str) -> None:
    assert "error" in levels(html)


@pytest.mark.parametrize(
    "html",
    [
        "<html><body><ul><li>x</li></ul></body></html>",
        "<html><body><p>x</p></body></html>",
        "<html><body><span style='position: absolute;'>x</span></body></html>",
        "<html><body>x<br/></body></html>",
    ],
)
def test_warnings_only(html: str) -> None:
    assert set(levels(html)) == {"warning"}


def test_bmp_check_mark_is_fine() -> None:
    assert check("<html><body>&#10004; passed \u2714 ok</body></html>") == []
