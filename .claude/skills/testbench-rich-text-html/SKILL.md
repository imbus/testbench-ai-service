---
name: testbench-rich-text-html
description: Use when writing, changing, reviewing or debugging HTML that ends up in a TestBench rich-text field - write-back templates (*.jinja) for description, review comment or execution comment, HTML built in agent code, protocol.json comments - or when such HTML looks wrong in TestBench (extra empty lines, list spacing, broken symbols).
---

# TestBench rich-text HTML

TestBench shows rich text in the **Sferyx HTML editor** (a Swing component of the desktop
client), not in a browser. A browser preview misleads; judge the markup by the rules below, the
linter and, for anything new, a Sferyx render.

## Rules

1. **Full document.** The field holds `<html><body>…</body></html>`, lowercase, nothing in
   `<head>`. `strip_html_body_tags` only removes exactly these tags.
2. **Escape all LLM text** with `utils.html_utils.escape_html()` (escapes, turns `\n` into
   `<br/>`) or Jinja `|e`. Templates here are not autoescaped. Formatting comes from the
   template, built around parsed, escaped values; raw LLM HTML never reaches TestBench.
3. **Line breaks sit between inline content only.** Sferyx turns a `<br/>` right before a block
   (`<ul>`, `<ol>`, `<div>`, `<table>`, `<pre>`, `<p>`, `<h*>`) into an extra empty line, and a
   `<br/>` before `</body>` into a trailing one. End the line by the block itself.
4. **Lists carry** `style='margin-top: 0; margin-bottom: 0;'`, otherwise they get a gap above
   and below.
5. **Headings are bold lines**: `<b>Title</b><br/>`. `<p>` and `<h1>`–`<h6>` add vertical space.
6. **Symbols are BMP characters paired with a word**: `&#10004; passed`. Colour emoji (✅ ❌ 🚀)
   render as outline glyphs or boxes.
7. **Generate your own markup.** The `<font face=… size=…>` that the desktop editor writes into
   existing fields stays in previous content only.

## Verified vocabulary

Seen correctly in TestBench (built-in templates, Sferyx render 2026-12-23):

| Pattern | Markup |
|---|---|
| Title line | `<b>AI Review - {{ current_time }}</b><br/>` |
| Emphasis | `<b>`, `<i>`, `<u>`, nested `<b><i><span style='color: #0b6e4f;'>x</span></i></b>` |
| Badge / highlight | `<span style='background-color: #ffe08a;'>text</span>` |
| List | `<ul style='margin-top: 0; margin-bottom: 0;'><li>…</li></ul>`, nested inside `<li>` |
| Kept line breaks | `<div style='white-space: pre-wrap;'>…</div>` |
| Table | `<table border='1'><tr><td>…</td></tr></table>` (renders compact; keep cells short) |
| Disclaimer | `utils.html_utils.build_disclaimer_html(text)` (`padding-top`, `border-top`, `width`, `font-size`) |

Safe CSS: `color`, `background-color`, `font-size`, `font-weight`, `font-style`,
`text-decoration`, `white-space`, `width`, `text-align`, `vertical-align`, `margin*`, `padding*`,
`border*`. Anything else is untested: render it first.

For Jinja templates that build markup, write the tags without whitespace between them
(`{%- … -%}`), as `templates/*/generate_test_ideas/test_case_set.jinja` does.

## Check

1. **Lint** every rendered output (in the agent's unit tests too):
   `python .claude/skills/testbench-rich-text-html/scripts/check_tb_html.py out.html` (or `-` for
   stdin). Errors exit 1; warnings point at markup outside the verified vocabulary.
2. **Render** new patterns as TestBench shows them:
   `bash .claude/skills/testbench-rich-text-html/scripts/render_tb_html.sh out.html out.png [width]`,
   then look at the PNG. Needs the client's `htmleditorenterprise-21.0.jar` and a JDK 8 (defaults
   point at `C:/Program Files/imbus/iTBClient_aktuell/lib/` and Temurin 8; override with
   `SFERYX_JAR` / `JDK_HOME`). Pass Windows paths (`cygpath -w`) from Git Bash. It needs a
   display; it does not run headless.

The linter's own tests: `uvx --with pytest pytest .claude/skills/testbench-rich-text-html/tests`.
