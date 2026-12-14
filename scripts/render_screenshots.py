"""Draw docs/screenshots/*.png from the session recorded by demo_session.py (terminal-style panels).

    python scripts/demo_session.py && python scripts/render_screenshots.py
"""
import json
import re
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "screenshots"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
SIZE, LINE, WIDTH_CHARS, PAD = 17, 25, 108, 28

BG, BAR, TEXT, DIM = "#0f1720", "#1c2733", "#d7dee6", "#7d8a97"
KEY, AGENT, HUMAN, GOOD, WARN, BAD = "#7cc4ff", "#b799ff", "#ffb86b", "#6ee7a0", "#ffd166", "#ff7a7a"

font = ImageFont.truetype(FONT, SIZE)
bold = ImageFont.truetype(BOLD, SIZE)


def wrap(line: str) -> list[str]:
    indent = len(line) - len(line.lstrip())
    return textwrap.wrap(line, WIDTH_CHARS, subsequent_indent=" " * (indent + 2), drop_whitespace=False) or [""]


def color_for(line: str) -> str | None:
    if "possible_prompt_injection" in line or '"error"' in line or "Error executing" in line:
        return BAD
    if '"found": true' in line or '"published"' in line or "approve_draft" in line:
        return GOOD
    if '"found": false' in line or '"status"' in line:
        return WARN
    return None


def step_lines(step: dict) -> list[tuple[str, str, bool]]:
    who_color = AGENT if step["who"] == "ai-agent" else HUMAN
    if step["kind"] == "note":
        return [(f"# {l}", DIM, False) for l in textwrap.wrap(step["name"], WIDTH_CHARS - 2)] + [("", TEXT, False)]
    verb = {"tool": "call", "resource": "read", "list": "list"}[step["kind"]]
    head = f"{step['who']} > {verb} {step['name']}"
    if step["args"]:
        head += " " + json.dumps(step["args"])
    lines = [(l, who_color, True) for l in textwrap.wrap(head, WIDTH_CHARS, subsequent_indent="    ")]
    for raw in json.dumps(step["result"], indent=2).splitlines():
        for l in wrap(raw):
            lines.append((l, color_for(l) or TEXT, False))
    lines.append(("", TEXT, False))
    return lines


def draw_line(d: ImageDraw.ImageDraw, x: int, y: int, text: str, color: str, is_bold: bool) -> None:
    if color != TEXT:
        d.text((x, y), text, font=bold if is_bold else font, fill=color)
        return
    m = re.match(r'^(\s*)("[^"]+":)(.*)$', text)  # colour JSON keys
    if not m:
        d.text((x, y), text, font=font, fill=TEXT)
        return
    d.text((x, y), m.group(1) + m.group(2), font=font, fill=KEY)
    d.text((x + font.getlength(m.group(1) + m.group(2)), y), m.group(3), font=font, fill=TEXT)


def render(name: str, title: str, steps: list[dict]) -> None:
    lines = [l for s in steps for l in step_lines(s)]
    width = int(PAD * 2 + font.getlength("x" * WIDTH_CHARS))
    height = 52 + PAD + LINE * len(lines) + PAD // 2
    img = Image.new("RGB", (width, height), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, width, 40], fill=BAR)
    for i, c in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        d.ellipse([16 + i * 22, 13, 30 + i * 22, 27], fill=c)
    d.text((96, 10), title, font=font, fill=DIM)
    y = 52 + PAD // 2
    for text, color, is_bold in lines:
        draw_line(d, PAD, y, text, color, is_bold)
        y += LINE
    OUT.mkdir(parents=True, exist_ok=True)
    img.save(OUT / name, optimize=True)
    print("saved", OUT / name, img.size)


def main() -> None:
    s = json.loads((ROOT / "docs" / "session.json").read_text())
    render("01-tools-by-role.png", "archivist over stdio: tools each role can see", s[0:2])
    render("02-cited-search-and-not-found.png", "search_documents: cited results, and found=false", s[2:4])
    render("03-prompt-injection-flagged.png", "a vendor email with text aimed at AI assistants", s[4:5])
    render("04-draft-review-publish.png", "agent drafts, a person reviews and publishes", s[6:12])
    render("05-resubmit-publish-audit.png", "fix, approve, search the published doc, audit log", s[12:])


if __name__ == "__main__":
    main()
