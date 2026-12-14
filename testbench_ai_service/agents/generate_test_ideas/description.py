"""Turn a test idea's plain-text description into blocks the write-back template formats.

The model writes each description after the test case description template:
an objective sentence, then sections such as *Preconditions*, *Steps*, *Checks*
and *Test Cases*. The template is the operator's to change, so the parsing does
not know the labels. It reads the layout instead:

- A **heading** is a short line on its own after a blank line (or at the start)
  with text right below it, that is neither a list item nor a numbered line and
  ends without punctuation.
- A line starting with ``-``, ``*`` or ``•`` is a **list item**; indenting it
  deeper than the item above nests it below that item.
- Every other non-blank line is a **line** of text, numbered lines included.
- A blank line is a **gap**; gaps next to a list are dropped, since the list
  already keeps its distance.

A **parameter** is a ``<name>`` that gets values in a numbered line, as in
``1. <browser>: Chrome``. Every occurrence of a parameter in the description is
marked with a colour of its own, in the order the parameters first get values.
Angle brackets that never get values, such as ``https://<host>:<port>``, stay
plain text.

The blocks carry unescaped text: the template escapes every segment.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

#: Colours of the parameters, in order of their first value; repeats once used up.
PARAMETER_COLORS = ("#99003d", "#00665c", "#6a1b9a", "#1f5fa8", "#a35200", "#2e7d32")
#: Longest line still read as a heading.
HEADING_MAX_CHARS = 60

LIST_ITEM = re.compile(r"^(?P<indent>\s*)[-*•]\s+(?P<text>.*)$")
NUMBERED_LINE = re.compile(r"^\s*\d+[.)]\s")
PARAMETER_VALUE = re.compile(r"<([^<>\n]+)>\s*:")
SENTENCE_END = (".", ":", ";", ",", "!", "?")


@dataclass(frozen=True)
class Segment:
    """A run of text, coloured when it is a parameter."""

    text: str
    color: str | None = None


@dataclass
class ListItem:
    """A list item with the items nested below it."""

    segments: list[Segment]
    children: list[ListItem] = field(default_factory=list)


@dataclass
class Block:
    """A heading, a line of text, a gap or a list."""

    kind: Literal["heading", "line", "gap", "list"]
    segments: list[Segment] = field(default_factory=list)
    items: list[ListItem] = field(default_factory=list)


def parameter_colors(text: str) -> dict[str, str]:
    """Map each parameter of *text*, as ``<name>``, to its colour."""
    names: list[str] = []
    for line in text.splitlines():
        if NUMBERED_LINE.match(line):
            for name in PARAMETER_VALUE.findall(line):
                if f"<{name}>" not in names:
                    names.append(f"<{name}>")
    return {name: PARAMETER_COLORS[i % len(PARAMETER_COLORS)] for i, name in enumerate(names)}


def segments(text: str, colors: dict[str, str]) -> list[Segment]:
    """Split *text* into plain runs and coloured parameters."""
    if not colors:
        return [Segment(text)]
    pattern = re.compile("|".join(re.escape(name) for name in colors))
    result: list[Segment] = []
    position = 0
    for match in pattern.finditer(text):
        if match.start() > position:
            result.append(Segment(text[position : match.start()]))
        result.append(Segment(match.group(), colors[match.group()]))
        position = match.end()
    if position < len(text):
        result.append(Segment(text[position:]))
    return result


def _is_heading(lines: list[str], index: int) -> bool:
    line = lines[index].strip()
    before_is_blank = index == 0 or not lines[index - 1].strip()
    after_has_text = index + 1 < len(lines) and bool(lines[index + 1].strip())
    return (
        before_is_blank
        and after_has_text
        and len(line) <= HEADING_MAX_CHARS
        and not line.endswith(SENTENCE_END)
        and not LIST_ITEM.match(line)
        and not NUMBERED_LINE.match(line)
    )


def _list_block(entries: list[tuple[int, str]], colors: dict[str, str]) -> Block:
    """Nest list entries, given as (indent, text), by their indentation."""
    roots: list[ListItem] = []
    stack: list[tuple[int, ListItem]] = []
    for indent, text in entries:
        item = ListItem(segments(text, colors))
        while stack and stack[-1][0] >= indent:
            stack.pop()
        (stack[-1][1].children if stack else roots).append(item)
        stack.append((indent, item))
    return Block("list", items=roots)


def description_blocks(text: str) -> list[Block]:
    """Read a test idea's description into headings, lines, gaps and lists.

    Args:
        text: The description as the model wrote it, plain text.

    Returns:
        The blocks in order, without leading, trailing or repeated gaps.
    """
    colors = parameter_colors(text)
    lines = [line.rstrip() for line in text.splitlines()]
    blocks: list[Block] = []
    entries: list[tuple[int, str]] = []

    def flush_list() -> None:
        if entries:
            blocks.append(_list_block(entries, colors))
            entries.clear()

    for index, line in enumerate(lines):
        if item := LIST_ITEM.match(line):
            entries.append((len(item["indent"].expandtabs(4)), item["text"].strip()))
            continue
        if not line.strip():
            if entries and _next_is_list_item(lines, index):
                continue
            flush_list()
            blocks.append(Block("gap"))
            continue
        flush_list()
        kind = "heading" if _is_heading(lines, index) else "line"
        blocks.append(Block(kind, segments(line.strip(), colors)))
    flush_list()
    return _tidy_gaps(blocks)


def _next_is_list_item(lines: list[str], index: int) -> bool:
    """Whether the next non-blank line after *index* is a list item."""
    for line in lines[index + 1 :]:
        if line.strip():
            return bool(LIST_ITEM.match(line))
    return False


def _tidy_gaps(blocks: list[Block]) -> list[Block]:
    """Drop gaps at the ends, next to a list and right after another gap."""
    tidy: list[Block] = []
    for index, block in enumerate(blocks):
        if block.kind == "gap":
            after = blocks[index + 1] if index + 1 < len(blocks) else None
            if (
                not tidy
                or after is None
                or tidy[-1].kind in {"gap", "list"}
                or after.kind in {"gap", "list"}
            ):
                continue
        tidy.append(block)
    return tidy
