#!/usr/bin/env python3
"""
Draw the illustration of the prompt harness, smarter.apps.backoffice.provider.services.text_completion.lib.harness.

Usage: harness-diagram.py [output folder]   (default: docs/source/_static, from the repository root)

- harness.svg: one prompt, from the person's message to the answer. SmarterHarness.harness() runs five steps (begin,
  prepare, ask the LLM, the tool rounds, finish); four answers of Smarter's own end a prompt before the LLM is
  called; a tool call may pause the prompt for the person or for an approver; the Provider's ProviderApi speaks the
  vendor's api; the toolkits offer and answer the tools; and the class is built from one mixin per step and rule.

Keep it true when a step, an early exit, a kind of pause, a ProviderApi or a toolkit loader changes. Edit the
function, run the script, and render the result to check it:
rsvg-convert -w 2100 docs/source/_static/harness.svg -o <scratchpad>/harness.png.
"""

import os
import sys
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(HERE, "../../.."))
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else os.path.join(REPO_ROOT, "docs/source/_static")

WIDTH = 1680
HEIGHT = 1116

SANS = "Inter, 'Helvetica Neue', Helvetica, Arial, sans-serif"
MONO = "'JetBrains Mono', 'SF Mono', Menlo, Consolas, monospace"

INK = "#14213d"
MUTED = "#5b6780"
FAINT = "#8a94a8"
LINE = "#d5dbe6"
PAPER = "#ffffff"
CANVAS = "#f6f8fb"

STEP = "#2457d6"
STEP_TINT = "#eaf0ff"
EXIT = "#c2410c"
EXIT_TINT = "#fff1e8"
PAUSE = "#6d28d9"
PAUSE_TINT = "#f3edff"
VENDOR = "#0f766e"
VENDOR_TINT = "#e6f6f4"
TOOL = "#a16207"
TOOL_TINT = "#fdf6e3"


class Svg:
    """An SVG document, built element by element."""

    def __init__(self, width: int, height: int):
        self.width = width
        self.height = height
        self.parts: list[str] = []

    def add(self, element: str) -> None:
        """Append an element."""
        self.parts.append(element)

    def text(self, x, y, content, size=13, color=INK, weight=400, anchor="start", family=SANS, spacing=0.0):
        """Write one line of text."""
        letter_spacing = f' letter-spacing="{spacing}"' if spacing else ""
        self.add(
            f'<text x="{x}" y="{y}" font-family="{family}" font-size="{size}" font-weight="{weight}" '
            f'fill="{color}" text-anchor="{anchor}"{letter_spacing}>{escape(content)}</text>'
        )

    def rect(self, x, y, w, h, fill=PAPER, stroke=LINE, radius=12, width=1.0, extra=""):
        """Draw a rounded rectangle."""
        self.add(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{fill}" '
            f'stroke="{stroke}" stroke-width="{width}"{extra}/>'
        )

    def path(self, d, color, width=2.0, marker="", dash="", fill="none"):
        """Draw a path."""
        marker_end = f' marker-end="url(#{marker})"' if marker else ""
        dasharray = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(
            f'<path d="{d}" fill="{fill}" stroke="{color}" stroke-width="{width}" '
            f'stroke-linecap="round" stroke-linejoin="round"{dasharray}{marker_end}/>'
        )

    def document(self) -> str:
        """The whole document."""
        defs = defs_block()
        body = "\n".join(self.parts)
        retval = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.width} {self.height}" '
            f'width="{self.width}" height="{self.height}" role="img" '
            f'aria-labelledby="harness-title harness-desc">\n'
            f'<title id="harness-title">The prompt harness</title>\n'
            f'<desc id="harness-desc">How SmarterHarness.harness() takes one prompt from the person\'s message to '
            f"the LLM's answer: five steps, the answers that skip the LLM, the pauses for a person or an approver, "
            f"the provider apis, the toolkits, and the mixins that the class is built from.</desc>\n"
            f"{defs}\n{body}\n</svg>\n"
        )
        return retval


def defs_block() -> str:
    """Arrowheads, shadows and gradients."""
    markers = []
    for name, color in (
        ("step", STEP),
        ("exit", EXIT),
        ("pause", PAUSE),
        ("vendor", VENDOR),
        ("tool", TOOL),
        ("ink", MUTED),
    ):
        markers.append(
            f'<marker id="{name}" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" '
            f'orient="auto-start-reverse"><path d="M0,1 L9,5 L0,9 z" fill="{color}"/></marker>'
        )
    retval = (
        "<defs>\n" + "\n".join(markers) + '\n<filter id="lift" x="-10%" y="-10%" width="120%" height="130%">'
        '<feDropShadow dx="0" dy="2" stdDeviation="3" flood-color="#14213d" flood-opacity="0.08"/></filter>'
        f'\n<linearGradient id="band" x1="0" y1="0" x2="1" y2="0">'
        f'<stop offset="0" stop-color="{STEP}"/><stop offset="1" stop-color="#4f7cf0"/></linearGradient>'
        "\n</defs>"
    )
    return retval


def chip(svg: Svg, x, y, w, label, color, tint, mono=False, h=26):
    """A small labelled pill."""
    svg.rect(x, y, w, h, fill=tint, stroke=tint, radius=h / 2)
    family = MONO if mono else SANS
    size = 11.5 if mono else 12.5
    svg.text(x + w / 2, y + h / 2 + 4.3, label, size=size, color=color, weight=500, anchor="middle", family=family)


def step_card(svg: Svg, x, y, w, h, number, title, method, rows):
    """A lifecycle step: its number, its title, its method, and what it does, top to bottom."""
    svg.rect(x, y, w, h, fill=PAPER, stroke=LINE, radius=14, extra=' filter="url(#lift)"')
    svg.add(f'<rect x="{x}" y="{y}" width="{w}" height="5" rx="2.5" fill="url(#band)"/>')
    svg.add(f'<circle cx="{x + 26}" cy="{y + 34}" r="13" fill="{STEP}"/>')
    svg.text(x + 26, y + 38.5, str(number), size=13, color=PAPER, weight=700, anchor="middle")
    svg.text(x + 48, y + 39, title, size=16.5, weight=700)
    svg.text(x + 18, y + 64, method, size=11.5, color=STEP, family=MONO, weight=500)
    row_y = y + 84
    for row in rows:
        if row.startswith("  "):
            # a sub-item of the row above it: indented, with a hollow bullet.
            svg.add(f'<circle cx="{x + 42}" cy="{row_y + 9}" r="2.6" fill="none" stroke="{STEP}" stroke-width="1.3"/>')
            svg.text(x + 53, row_y + 13.5, row.strip(), size=12.5, color=MUTED)
        else:
            svg.add(f'<circle cx="{x + 24}" cy="{row_y + 9}" r="3" fill="{STEP}" opacity="0.55"/>')
            svg.text(x + 36, row_y + 13.5, row, size=13, color=INK)
        row_y += 27


def header(svg: Svg) -> None:
    """The title and the one line that says what the harness is."""
    svg.rect(0, 0, WIDTH, HEIGHT, fill=CANVAS, stroke=CANVAS, radius=0)
    svg.text(40, 58, "The prompt harness", size=30, weight=800, spacing=-0.4)
    svg.text(
        40,
        86,
        "One prompt of a chat session, from the person's message to the LLM's answer, for every LLMClient and every provider.",
        size=15,
        color=MUTED,
    )
    svg.text(
        WIDTH - 40,
        58,
        "smarter.apps.backoffice.provider.services.text_completion.lib.harness",
        size=12.5,
        color=FAINT,
        anchor="end",
        family=MONO,
    )


def callers(svg: Svg) -> None:
    """Who sends a prompt, and the one entry point."""
    x = 40
    svg.text(x, 140, "PROMPTED FROM", size=11, color=FAINT, weight=700, spacing=1.2)
    for index, label in enumerate(("Smarter Chat", "Web console workbench", "Chat API")):
        y = 156 + index * 40
        svg.rect(x, y, 170, 30, fill=PAPER, stroke=LINE, radius=8)
        svg.text(x + 85, y + 20, label, size=12.5, weight=600, anchor="middle")
        svg.path(f"M {x + 170} {y + 15} C {x + 200} {y + 15}, {x + 190} 216, 232 216", MUTED, width=1.4)
    svg.rect(40, 290, 170, 62, fill=INK, stroke=INK, radius=10)
    svg.text(125, 316, "SmarterHarness", size=13.5, color=PAPER, weight=700, anchor="middle")
    svg.text(125, 336, ".harness()", size=12.5, color="#a9c1ff", anchor="middle", family=MONO)
    svg.path("M 232 216 L 232 321 L 214 321", MUTED, width=1.4)
    svg.path("M 210 321 L 246 321", INK, width=2.2, marker="ink")


def lifecycle(svg: Svg) -> None:
    """The five steps, left to right, with the loop of tool rounds."""
    top = 140
    height = 300
    cards = (
        (
            250,
            205,
            "Begin",
            "begin_prompt()",
            [
                "Reset its state",
                "Route the prompt:",
                "  a new message",
                "  a decision it waited for",
                "  a waiting approval",
            ],
        ),
        (
            485,
            265,
            "Prepare",
            "prepare_prompt()",
            [
                "Settings, or A/B variant",
                "Budgets allow it",
                "Saved thread + message",
                "Input guardrails",
                "Cached answer?",
                "The Interview's turn",
                "Tools to offer",
            ],
        ),
        (
            780,
            250,
            "Ask the LLM",
            "send_first_request()",
            ["Thread to the Provider", "Retry what the model rejects", "Output guardrails", "Text, or tool calls"],
        ),
        (
            1060,
            320,
            "Tool rounds",
            "run_tool_rounds()",
            [
                "Is the tool still offered?",
                "Wait for a person or approver?",
                "Within the tool budget?",
                "Its toolkit answers",
                "Tool guardrails screen it",
                "Result into the thread",
                "Ask again, until text",
            ],
        ),
        (
            1410,
            230,
            "Finish",
            "finish_prompt()",
            [
                "Side-by-side pair",
                "Cache a first answer",
                "Charge each resource",
                "Save the thread",
                "The chat API response",
            ],
        ),
    )
    for number, (x, w, title, method, rows) in enumerate(cards, start=1):
        step_card(svg, x, top, w, height, number, title, method, rows)
    # the arrows between the steps.
    mid = top + 150
    for left, right in ((455, 485), (750, 780), (1030, 1060), (1380, 1410)):
        svg.path(f"M {left + 2} {mid} L {right - 3} {mid}", STEP, width=2.4, marker="step")
    # the tool rounds' loop: from the last row back up to the first, inside the card.
    svg.path("M 1342 393 C 1368 393, 1368 233, 1346 233", STEP, width=2, marker="step")
    svg.text(1096, 428, "until text, or max_tool_rounds", size=11.5, color=STEP, weight=600, family=MONO)


def early_exits(svg: Svg) -> None:
    """The answers of Smarter's own, which skip the LLM and go straight to Finish, and any other error."""
    x, y, w, h = 250, 478, 500, 296
    svg.rect(x, y, w, h, fill=EXIT_TINT, stroke="#f6cfb5", radius=14)
    svg.text(x + 20, y + 30, "Answered without the LLM", size=15, weight=700, color=EXIT)
    svg.text(x + 20, y + 50, "an exception that harness() catches", size=12, color=MUTED)
    labels = (
        ("Cached answer", "PromptCacheHit"),
        ("Interview step", "InterviewTurn"),
        ("Guardrail blocked", "GuardrailBlockedError"),
        ("Budget used up", "SmarterBudgetExceededError"),
    )
    chip_y = y + 66
    for label, exception in labels:
        svg.rect(x + 20, chip_y, w - 40, 38, fill=PAPER, stroke="#f6cfb5", radius=9)
        svg.text(x + 36, chip_y + 24, label, size=13, weight=600)
        svg.text(x + w - 36, chip_y + 24, exception, size=11, color=EXIT, anchor="end", family=MONO)
        chip_y += 46
    svg.text(x + 20, y + h - 20, "then straight to", size=12.5, color=MUTED)
    svg.add(f'<circle cx="{x + 134}" cy="{y + h - 24.5}" r="9.5" fill="{STEP}"/>')
    svg.text(x + 134, y + h - 20.5, "5", size=11, color=PAPER, weight=700, anchor="middle")
    svg.text(x + 151, y + h - 20, "Finish, with", size=12.5, color=MUTED)
    svg.text(x + 229, y + h - 20, "answer_without_llm()", size=12, color=EXIT, family=MONO)
    # from Prepare, where they start, down into the band.
    svg.path("M 617 440 L 617 476", EXIT, width=2, dash="5 5", marker="exit")
    # any other exception becomes an error response, which Finish returns.
    svg.rect(1410, 478, 230, 58, fill=PAPER, stroke="#f6cfb5", radius=10)
    svg.text(1525, 501, "Any other error", size=13, weight=600, anchor="middle", color=EXIT)
    svg.text(1525, 521, "the provider's or Smarter's", size=11, color=MUTED, anchor="middle")
    svg.path("M 1525 478 L 1525 444", EXIT, width=2, dash="5 5", marker="exit")


def vendors(svg: Svg) -> None:
    """The ProviderApi that speaks each vendor's api, which Ask the LLM and the tool rounds both send through."""
    x, y, w, h = 780, 478, 600, 124
    svg.rect(x, y, w, h, fill=VENDOR_TINT, stroke="#bfe5df", radius=14)
    svg.rect(x + 18, y + 22, 150, 56, fill=PAPER, stroke="#bfe5df", radius=10)
    svg.text(x + 93, y + 46, "ProviderApi", size=13.5, weight=700, anchor="middle", color=VENDOR)
    svg.text(x + 93, y + 65, "per Provider", size=11, color=MUTED, anchor="middle")
    apis = (("OpenAI Chat Completions", "v1/chat/completions"), ("Anthropic Messages", "v1/messages"))
    api_y = y + 16
    for title, endpoint in apis:
        svg.rect(x + 222, api_y, 214, 32, fill=PAPER, stroke="#bfe5df", radius=8)
        svg.text(x + 234, api_y + 14, title, size=11.5, weight=600)
        svg.text(x + 234, api_y + 27, endpoint, size=10, color=VENDOR, family=MONO)
        svg.path(
            f"M {x + 168} {y + 50} C {x + 196} {y + 50}, {x + 196} {api_y + 16}, {x + 219} {api_y + 16}",
            VENDOR,
            width=1.6,
            marker="vendor",
        )
        svg.path(
            f"M {x + 436} {api_y + 16} C {x + 462} {api_y + 16}, {x + 462} {y + 50}, {x + 477} {y + 50}",
            VENDOR,
            width=1.6,
            marker="vendor",
        )
        api_y += 40
    svg.rect(x + 480, y + 22, 102, 56, fill=VENDOR, stroke=VENDOR, radius=10)
    svg.text(x + 531, y + 46, "LLM", size=14, weight=700, color=PAPER, anchor="middle")
    svg.text(x + 531, y + 64, "provider", size=11, color="#c9f1ea", anchor="middle")
    svg.text(
        x + 18,
        y + h - 16,
        "The thread stays in OpenAI's types, Smarter's own format; each request is translated.",
        size=11.5,
        color=VENDOR,
    )
    # Ask the LLM and the tool rounds both send requests through it.
    svg.path(f"M 873 440 L 873 {y + 19}", VENDOR, width=2, marker="vendor")
    svg.path(f"M 1110 440 C 1110 470, 960 462, 948 {y + 19}", VENDOR, width=2, marker="vendor")


def pauses(svg: Svg) -> None:
    """A tool call that waits: for the person in the chat, or for an approver."""
    y = 664
    boxes = (
        (
            780,
            "For the person in the chat",
            "confirmation",
            ("Paused, with the call unanswered.", "The next prompt allows or declines it."),
        ),
        (
            1215,
            "For an approver",
            "approval",
            ("Queued, and emailed to the approvers.", "A worker finishes it with the decision."),
        ),
    )
    for box_x, title, waits_for, lines in boxes:
        svg.rect(box_x, y, 425, 110, fill=PAUSE_TINT, stroke="#ddd0fb", radius=14)
        svg.add(f'<circle cx="{box_x + 28}" cy="{y + 30}" r="11" fill="none" stroke="{PAUSE}" stroke-width="2"/>')
        svg.add(f'<rect x="{box_x + 24}" y="{y + 25}" width="3" height="10" rx="1" fill="{PAUSE}"/>')
        svg.add(f'<rect x="{box_x + 29.5}" y="{y + 25}" width="3" height="10" rx="1" fill="{PAUSE}"/>')
        svg.text(box_x + 48, y + 35, title, size=14.5, weight=700, color=PAUSE)
        chip(svg, box_x + 425 - 130, y + 18, 114, waits_for, PAUSE, PAPER, mono=True, h=24)
        line_y = y + 66
        for line in lines:
            svg.text(box_x + 22, line_y, line, size=12.5, color=INK)
            line_y += 21
    # from the tool rounds, down the gap beside the provider apis, to both kinds of wait.
    svg.path("M 1372 440 C 1395 452, 1395 460, 1395 476 L 1395 622", PAUSE, width=2, dash="2 5")
    svg.path("M 992 622 L 1427 622", PAUSE, width=2, dash="2 5")
    svg.path("M 992 622 L 992 660", PAUSE, width=2, marker="pause")
    svg.path("M 1427 622 L 1427 660", PAUSE, width=2, marker="pause")
    svg.text(1012, 648, "A TOOL CALL MAY WAIT", size=11, color=FAINT, weight=700, spacing=1.2)


def toolkits(svg: Svg) -> None:
    """The toolkits that offer tools in Prepare, and answer their calls in the tool rounds."""
    x, y = 250, 812
    svg.text(
        x, y, "TOOLKITS: OFFERED IN PREPARE, ANSWERED IN THE TOOL ROUNDS", size=11, color=FAINT, weight=700, spacing=1.2
    )
    svg.rect(x, y + 14, 1390, 84, fill=TOOL_TINT, stroke="#f0e1b5", radius=14)
    groups = (
        ("The LLMClient's resources", ("Plugins", "MCP servers", "Extensions", "Vectorsearches")),
        ("Answered by Smarter", ("Memory", "Actions", "Media", "Agents", "Interview cart")),
    )
    group_x = x + 22
    for title, names in groups:
        svg.text(group_x, y + 42, title, size=13, weight=700, color=TOOL)
        chip_x = group_x
        for name in names:
            chip_w = 18 + len(name) * 7.4
            chip(svg, chip_x, y + 56, chip_w, name, INK, PAPER, h=28)
            chip_x += chip_w + 8
        group_x = chip_x + 70
    svg.text(x + 1370, y + 42, "one registry, one namespace of function names", size=12, color=MUTED, anchor="end")
    svg.text(x + 1370, y + 76, "llmtool.toolkit_loaders", size=11.5, color=TOOL, anchor="end", family=MONO)


def mixins(svg: Svg) -> None:
    """The class: one mixin per lifecycle step, on one mixin per rule."""
    x, y = 40, 946
    svg.text(x, y, "BUILT FROM MIXINS", size=11, color=FAINT, weight=700, spacing=1.2)
    svg.rect(x, y + 14, 1600, 132, fill=PAPER, stroke=LINE, radius=14)
    rows = (
        ("lifecycle/", STEP, STEP_TINT, ("begin", "prepare", "llm_requests", "local_answers", "failures", "finish")),
        (
            "base/",
            INK,
            "#eef1f6",
            (
                "state",
                "settings",
                "messages",
                "message_thread",
                "tools",
                "toolkits",
                "tool_calls",
                "confirmations",
                "approvals",
                "guardrails",
                "caching",
                "interview",
                "side_by_side",
                "completions",
                "model_warnings",
                "charges",
            ),
        ),
    )
    row_y = y + 34
    for label, color, tint, names in rows:
        svg.text(x + 22, row_y + 18, label, size=12.5, weight=700, color=color, family=MONO)
        chip_x = x + 112
        for name in names:
            chip_w = 16 + len(name) * 7.0
            chip(svg, chip_x, row_y, chip_w, name, color, tint, mono=True, h=26)
            chip_x += chip_w + 7
        row_y += 44
    svg.text(x + 22, y + 132, "SmarterHarness", size=12, weight=700, family=MONO)
    svg.text(
        x + 140,
        y + 132,
        "extends FinishPromptMixin, which builds on each step before it; the steps build on the rules in base/.",
        size=12,
        color=MUTED,
    )


def legend(svg: Svg) -> None:
    """What each color means, in the empty column under the entry point."""
    x, y = 40, 478
    svg.text(x, y + 4, "KEY", size=11, color=FAINT, weight=700, spacing=1.2)
    entries = (
        (STEP, "The prompt's steps", False),
        (EXIT, "Answers that skip the LLM", True),
        (PAUSE, "A tool call that waits", True),
        (VENDOR, "The provider's api", False),
        (TOOL, "The tools it may call", False),
    )
    entry_y = y + 26
    for color, label, dashed in entries:
        dash = "5 5" if dashed and color == EXIT else ("2 5" if dashed else "")
        svg.path(f"M {x} {entry_y} L {x + 28} {entry_y}", color, width=2.4, dash=dash)
        svg.text(x + 38, entry_y + 4.5, label, size=12.5, color=INK)
        entry_y += 28


def draw() -> str:
    """The whole illustration."""
    svg = Svg(WIDTH, HEIGHT)
    header(svg)
    callers(svg)
    legend(svg)
    lifecycle(svg)
    early_exits(svg)
    pauses(svg)
    vendors(svg)
    toolkits(svg)
    mixins(svg)
    retval = svg.document()
    return retval


def main() -> int:
    """Write harness.svg."""
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, "harness.svg")
    with open(path, "w", encoding="utf-8") as svg_file:
        svg_file.write(draw())
    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
