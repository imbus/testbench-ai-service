"""Lint HTML that is written into a TestBench rich-text field.

TestBench shows rich text in the Sferyx HTML editor (Swing), which renders differently from a
browser. This checks the rules of the testbench-rich-text-html skill.

Usage: python check_tb_html.py FILE [FILE ...]   (``-`` reads stdin)
Exit code 1 if any error was found; warnings alone exit 0.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

ALLOWED_TAGS = {
    "html", "body", "b", "strong", "i", "em", "u", "s", "sub", "sup", "span", "div", "br",
    "ul", "ol", "li", "table", "thead", "tbody", "tr", "td", "th", "pre", "code",
}  # fmt: skip
SPACING_TAGS = {"p", "h1", "h2", "h3", "h4", "h5", "h6"}
FORBIDDEN_TAGS = {
    "script", "style", "head", "link", "meta", "iframe", "object", "embed", "form", "input",
    "button", "font", "img",
}  # fmt: skip
BLOCK_TAGS = {"ul", "ol", "div", "table", "pre", "p", "h1", "h2", "h3", "h4", "h5", "h6"}
LIST_TAGS = {"ul", "ol"}
SAFE_CSS = {
    "color", "background-color", "font-size", "font-weight", "font-style", "text-decoration",
    "white-space", "width", "text-align", "vertical-align",
    "margin", "margin-top", "margin-bottom", "margin-left", "margin-right",
    "padding", "padding-top", "padding-bottom", "padding-left", "padding-right",
    "border", "border-top", "border-bottom", "border-left", "border-right", "border-collapse",
}  # fmt: skip
BR_BEFORE_BLOCK = re.compile(r"<br\s*/?>\s*<(" + "|".join(sorted(BLOCK_TAGS)) + r")\b", re.I)
BR_BEFORE_END = re.compile(r"<br\s*/?>\s*</body>", re.I)
EMOJI = re.compile("[\U00010000-\U0010ffff\ufe0f\u2705\u274c\u274e\u2b50\u2b55]")


@dataclass(frozen=True)
class Finding:
    level: str  # "error" or "warning"
    message: str

    def __str__(self) -> str:
        return f"{self.level}: {self.message}"


class _Walker(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.findings: list[Finding] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._tag(tag, attrs)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._tag(tag, attrs)

    def _tag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._check_tag_name(tag)
        attributes = dict(attrs)
        self.findings += [
            Finding("error", f"event attribute {name}= on <{tag}>")
            for name in attributes
            if name.startswith("on")
        ]
        self._check_style(tag, _parse_style(attributes.get("style") or ""))

    def _check_tag_name(self, tag: str) -> None:
        if tag in FORBIDDEN_TAGS:
            self.findings.append(Finding("error", f"<{tag}> is not allowed"))
        elif tag in SPACING_TAGS:
            self.findings.append(
                Finding(
                    "warning", f"<{tag}> adds vertical space in TestBench; prefer <b>...</b><br/>"
                )
            )
        elif tag not in ALLOWED_TAGS:
            self.findings.append(Finding("warning", f"<{tag}> is outside the verified tags"))

    def _check_style(self, tag: str, properties: dict[str, str]) -> None:
        self.findings += [
            Finding("warning", f"CSS '{key}' on <{tag}> is outside the safe vocabulary")
            for key in properties
            if key not in SAFE_CSS
        ]
        if tag in LIST_TAGS and not (
            _is_zero(properties.get("margin-top")) and _is_zero(properties.get("margin-bottom"))
        ):
            self.findings.append(
                Finding(
                    "warning",
                    f"<{tag}> without style='margin-top: 0; margin-bottom: 0;' gets extra space",
                )
            )


def _parse_style(style: str) -> dict[str, str]:
    properties = {}
    for declaration in style.split(";"):
        if ":" in declaration:
            key, value = declaration.split(":", 1)
            properties[key.strip().lower()] = value.strip()
    return properties


def _is_zero(value: str | None) -> bool:
    return value is not None and re.fullmatch(r"0(px|em|pt)?", value) is not None


def check(html: str) -> list[Finding]:
    findings: list[Finding] = []
    stripped = html.strip()
    if not (stripped.startswith("<html>") and stripped.endswith("</html>") and "<body" in stripped):
        findings.append(
            Finding("error", "not a full lowercase <html><body>...</body></html> document")
        )
    if BR_BEFORE_BLOCK.search(html):
        findings.append(
            Finding("error", "<br/> right before a block element renders as an extra empty line")
        )
    if BR_BEFORE_END.search(html):
        findings.append(Finding("warning", "<br/> at the end of the body adds an empty line"))
    for char in sorted(set(EMOJI.findall(html))):
        findings.append(
            Finding(
                "error",
                f"emoji/non-BMP character U+{ord(char):04X} renders as an outline glyph or box; "
                "use a BMP symbol such as &#10004; with a word",
            )
        )
    walker = _Walker()
    walker.feed(html)
    walker.close()
    return findings + walker.findings


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__, file=sys.stderr)
        return 2
    failed = False
    for path in argv:
        html = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
        for finding in check(html):
            print(f"{path}: {finding}")
            failed = failed or finding.level == "error"
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
