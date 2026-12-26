#!/usr/bin/env python3
"""
Draw the illustrations of docs/source/smarter-resources/smarter-proxy.rst, docs/source/_static/proxy/*.svg.

Usage: proxy-diagrams.py [output folder]   (default: the folder above, from the repository root)

- one-route.svg: every team's AI traffic converges on the Smarter Proxy, which fans out to the LLM providers.
- six-steps.svg: the six steps that the Proxy takes on every request, in the order of the page's How It Works.
- controls.svg: what an organization controls with the Proxy alone: cost, control, guardrails and the journal.
- budgets.svg: sample budgets against spending, one of them at its limit (a 402 until the period renews).
- platform-layers.svg: the layers of the platform that are built on the Proxy, and inherit its controls.

Each illustration is one function, named after its file. They have the look of the illustrations of the blog post
"Getting Started With the Smarter Proxy" (blog.smarter.sh, 2026-12-09): white, navy ink, and one color per team or
step. They describe smarter.apps.backoffice.proxy (its view's steps, allowedPaths, budgets, guardrails and journal): keep them
true when it changes. Edit a function, run the script, and render the result to check it:
rsvg-convert -w 1680 <svg> -o <scratchpad>/<name>.png.
"""

import os
import sys
from xml.sax.saxutils import escape

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../.."))
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else os.path.join(REPO_ROOT, "docs/source/_static/proxy")

FONT = "Inter, 'Helvetica Neue', Lato, Arial, sans-serif"
MONO = "SFMono-Regular, Menlo, Consolas, monospace"

NAVY = "#1C2A4A"
INK2 = "#5B6478"
GREY_LINE = "#E6EAF1"
PAPER = "#F3F6FA"
ORANGE = "#F7931E"
TEAL = "#14A39E"
YELLOW = "#F2B705"
BLUE = "#2F6FE8"
RED = "#D9461E"

# Line icons on a 24-unit grid, drawn in white on a colored disc.
ICONS = {
    "gauge": '<path d="M4 17a8 8 0 1 1 16 0"/><path d="M12 17l4-5"/><circle cx="12" cy="17" r="1.2"/>',
    "bars": '<path d="M6 20v-5M12 20V9M18 20V4"/>',
    "merge": '<path d="M4 5l7 7-7 7M11 12h9M17 9l3 3-3 3"/>',
    "bank": '<path d="M3 9l9-5 9 5M5 10v8M10 10v8M14 10v8M19 10v8M3 20h18"/>',
    "key": '<circle cx="7.5" cy="12" r="3.5"/><path d="M11 12h10M17 12v3M20 12v3"/>',
    "shield": '<path d="M12 3l8 3v6c0 4.5-3.4 8.2-8 9-4.6-.8-8-4.5-8-9V6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/>',
    "funnel": '<path d="M3 4h18l-7 8.5V19l-4 2v-8.5z"/>',
    "document": '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M9 12h6M9 16h6"/>',
    "chat": '<path d="M4 5h16v11H11l-4.5 4v-4H4z"/><path d="M8 9h8M8 12.5h5"/>',
    "lock": '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3M12 14.5v2"/>',
    "tree": '<rect x="9" y="3" width="6" height="5" rx="1"/><rect x="3" y="16" width="6" height="5" rx="1"/>'
    '<rect x="15" y="16" width="6" height="5" rx="1"/><path d="M12 8v4M6 16v-4h12v4"/>',
    "database": '<ellipse cx="12" cy="6" rx="7" ry="3"/><path d="M5 6v12c0 1.7 3.1 3 7 3s7-1.3 7-3V6"/>'
    '<path d="M5 12c0 1.7 3.1 3 7 3s7-1.3 7-3"/>',
    "growth": '<path d="M4 17l5.5-5.5 4 4L20 8.5M14.5 8H20.5V14"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c5 5 5 13 0 18M12 3c-5 5-5 13 0 18"/>',
    "laptop": '<rect x="5" y="5" width="14" height="10" rx="1.5"/><path d="M2.5 19h19"/>',
    "people": '<circle cx="9" cy="8" r="3"/><path d="M3 19c0-3.5 2.5-6 6-6s6 2.5 6 6"/>'
    '<path d="M15.5 5.2a3 3 0 0 1 0 5.6M17.5 13.5c2 .8 3.5 2.8 3.5 5.5"/>',
    "code": '<path d="M8 7l-5 5 5 5M16 7l5 5-5 5M13.5 5l-3 14"/>',
    "branch": '<circle cx="6" cy="5.5" r="2.5"/><circle cx="6" cy="18.5" r="2.5"/>'
    '<circle cx="18" cy="8" r="2.5"/><path d="M6 8v8M18 10.5c0 4-6 3-11 6"/>',
    "cart": '<path d="M3 4h3l2.5 11h9.5l2.5-8H7"/><circle cx="10" cy="19" r="1.3"/><circle cx="17" cy="19" r="1.3"/>',
    "chip": '<rect x="7" y="7" width="10" height="10" rx="1.5"/>'
    '<path d="M10 7V3M14 7V3M10 21v-4M14 21v-4M7 10H3M7 14H3M21 10h-4M21 14h-4"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
}


class Svg:
    """An SVG document, built one element at a time."""

    def __init__(self, width: int, height: int, title: str, description: str):
        self.width = width
        self.height = height
        self.parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" '
            f'height="{height}" role="img" aria-labelledby="t d">',
            f'<title id="t">{escape(title)}</title>',
            f'<desc id="d">{escape(description)}</desc>',
            f'<rect width="{width}" height="{height}" fill="#FFFFFF"/>',
        ]

    def add(self, element: str) -> None:
        self.parts.append(element)

    def save(self, name: str) -> None:
        self.parts.append("</svg>")
        os.makedirs(OUT_DIR, exist_ok=True)
        path = os.path.join(OUT_DIR, f"{name}.svg")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(self.parts) + "\n")
        print(f"wrote {os.path.relpath(path, REPO_ROOT)}")


def text(svg, x, y, s, size=16, weight=400, fill=NAVY, anchor="start"):
    """One line of text."""
    svg.add(
        f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" '
        f'fill="{fill}" text-anchor="{anchor}">{escape(s)}</text>'
    )


def mono(svg, x, y, s, size=16, fill="#2558BF"):
    """One line of code, or of resource names."""
    svg.add(
        f'<text x="{x}" y="{y}" font-family="{MONO}" font-size="{size}" font-weight="600" fill="{fill}" '
        f'xml:space="preserve">{escape(s)}</text>'
    )


def lines(svg, x, y, rows, size=16, leading=22, fill=INK2, anchor="start", weight=400):
    """Several lines of text, one below the other."""
    for index, row in enumerate(rows):
        text(svg, x, y + index * leading, row, size=size, fill=fill, anchor=anchor, weight=weight)


def station(svg, x, y, color, r=14):
    """A ring, like a station on a transit map."""
    svg.add(f'<circle cx="{x}" cy="{y}" r="{r}" fill="#FFFFFF" stroke="{color}" stroke-width="{r * 0.55:.1f}"/>')


def track(svg, points, color, width=10):
    """A thick line through the points, with rounded joins."""
    path = " ".join(f"{x},{y}" for x, y in points)
    svg.add(
        f'<polyline points="{path}" fill="none" stroke="{color}" stroke-width="{width}" '
        f'stroke-linejoin="round" stroke-linecap="round"/>'
    )


def icon_disc(svg, x, y, icon, color, r=34):
    """A colored disc with a white line icon in it, centered on x, y."""
    svg.add(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{color}"/>')
    scale = r / 20
    left = x - 12 * scale
    top = y - 12 * scale
    svg.add(
        f'<g transform="translate({left:.1f},{top:.1f}) scale({scale:.3f})" fill="none" stroke="#FFFFFF" '
        f'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">{ICONS[icon]}</g>'
    )


# ---------------------------------------------------------------------------------------------------------------
# The illustrations
# ---------------------------------------------------------------------------------------------------------------
def one_route():
    """Every team's AI traffic converges on the Proxy, which fans out to the providers."""
    svg = Svg(
        1200,
        720,
        "Every AI request in the organization, through one route",
        "Lines from four teams, Marketing, Customer support, Finance and Engineering, converge on the Smarter "
        "Proxy, which holds the keys, budgets, usage and access in one place, then continue to the LLM providers: "
        "OpenAI, Anthropic, Google Gemini and self-hosted models.",
    )
    center_x = 600
    center_y = 330
    teams = [("Marketing", ORANGE), ("Customer support", TEAL), ("Finance", YELLOW), ("Engineering", BLUE)]
    providers = ["OpenAI", "Anthropic", "Google Gemini", "Self-hosted models"]
    rows = [200, 290, 380, 470]
    text(svg, 250, 150, "Your teams", size=17, fill=INK2, anchor="end")
    text(svg, 950, 150, "Your LLM providers", size=17, fill=INK2)

    # the teams' lines, each into its own lane at the Proxy's left edge
    lanes = [center_x - 160, center_x - 160, center_x - 160, center_x - 160]
    lane_y = [center_y - 24, center_y - 8, center_y + 8, center_y + 24]
    for index, (name, color) in enumerate(teams):
        y = rows[index]
        start_x = 290
        bend_x = 400 + abs(y - lane_y[index]) * 0.2
        track(svg, [(start_x, y), (bend_x - 40, y), (bend_x + 10, lane_y[index]), (lanes[index], lane_y[index])], color)
        station(svg, start_x, y, color)
        text(svg, start_x - 28, y + 6, name, size=21, weight=700, anchor="end")

    # the providers' lines, out of the Proxy's right edge
    for index, name in enumerate(providers):
        y = rows[index]
        end_x = 920
        bend_x = 820 - abs(y - lane_y[index]) * 0.2
        track(
            svg,
            [(center_x + 160, lane_y[index]), (bend_x - 10, lane_y[index]), (bend_x + 40, y), (end_x, y)],
            NAVY,
        )
        station(svg, end_x, y, NAVY)
        text(svg, end_x + 28, y + 7, name, size=21, weight=600)

    # the Proxy
    svg.add(
        f'<rect x="{center_x - 165}" y="{center_y - 55}" width="330" height="110" rx="55" fill="#FFFFFF" '
        f'stroke="{NAVY}" stroke-width="8"/>'
    )
    text(svg, center_x, center_y + 11, "Smarter Proxy", size=32, weight=700, anchor="middle")
    text(
        svg,
        center_x,
        center_y + 95,
        "Keys, budgets, usage and access in one place",
        size=17,
        fill=INK2,
        anchor="middle",
    )

    svg.add(f'<rect x="0" y="610" width="1200" height="110" fill="{PAPER}"/>')
    text(svg, 600, 673, "Every AI request in the organization, through one route", size=24, weight=700, anchor="middle")
    svg.save("one-route")


def six_steps():
    """The six steps on every request, in the order of the page's How It Works."""
    svg = Svg(
        1200,
        330,
        "Six steps, in order, on every request",
        "From your application to the LLM provider and back: 1, who is calling: the caller's Smarter API key; "
        "2, is it allowed: an active Proxy, an allowed path, budget left; 3, check the prompt: input guardrails "
        "screen what goes out; 4, proxy the call: Smarter calls the provider with its own API key; 5, check the "
        "answer: output guardrails screen what comes back; 6, record it: a journal entry, and the tokens charged.",
    )
    steps = [
        ("Who is calling?", ["Checks the caller's", "Smarter API key"], BLUE),
        ("Is it allowed?", ["Active Proxy, allowed", "path, budget left"], YELLOW),
        ("Check the prompt", ["Guardrails screen", "what goes out"], TEAL),
        ("Proxy the call", ["Smarter sends it, with", "the provider's key"], ORANGE),
        ("Check the answer", ["Guardrails screen", "what comes back"], TEAL),
        ("Record it", ["Journal entry, and", "tokens charged"], NAVY),
    ]
    left = 115
    spacing = 194
    y = 135
    text(svg, 45, 70, "From your application", size=17, fill=INK2)
    text(svg, 1155, 70, "To the LLM provider, and back", size=17, fill=INK2, anchor="end")
    for index in range(len(steps) - 1):
        x1 = left + index * spacing
        x2 = x1 + spacing
        track(svg, [(x1, y), (x2, y)], steps[index][2], width=12)
    for index, (title, detail, color) in enumerate(steps):
        x = left + index * spacing
        station(svg, x, y, color, r=26)
        text(svg, x, y + 76, f"{index + 1}. {title}", size=19, weight=700, anchor="middle")
        lines(svg, x, y + 108, detail, size=15.5, leading=22, anchor="middle")
    svg.save("six-steps")


def controls():
    """What an organization controls with the Proxy alone."""
    svg = Svg(
        1200,
        1180,
        "What you control with the Smarter Proxy",
        "Two columns of cards. Under Cost: budgets, cost transparency, and provider consolidation. Under Control: "
        "provider control, access control and usage control. Below both: guardrails and content moderation on "
        "every prompt and answer, and an audit trail of every request in the Smarter Journal.",
    )
    column_w = 556
    gap = 28
    left_x = 30
    right_x = left_x + column_w + gap
    for x, label, color in ((left_x, "Cost", ORANGE), (right_x, "Control", NAVY)):
        svg.add(f'<rect x="{x}" y="30" width="{column_w}" height="86" rx="14" fill="{color}"/>')
        text(svg, x + 32, 87, label, size=36, weight=700, fill="#FFFFFF")

    cost = [
        (
            "gauge",
            "Budgets",
            [
                "Limits per hour, day, week or month, in",
                "dollars or tokens, for an account, a user,",
                "an API key or the Proxy. At the limit,",
                "requests stop.",
            ],
        ),
        (
            "bars",
            "Cost transparency",
            [
                "Every token is charged to the Proxy, the",
                "caller, their account and their API key,",
                "so you see what each provider costs",
                "as it's spent.",
            ],
        ),
        (
            "merge",
            "Provider consolidation",
            ["One account and one bill per provider,", "owned by the organization, instead of", "spread across teams."],
        ),
    ]
    control = [
        (
            "bank",
            "Provider control",
            [
                "You decide which LLM providers the",
                "organization uses, and which of each",
                "one's endpoints callers may reach.",
            ],
        ),
        (
            "key",
            "Access control",
            [
                "Each team or application gets its own",
                "Smarter API key, which can expire or be",
                "revoked at any time. Provider keys never",
                "leave Smarter.",
            ],
        ),
        (
            "shield",
            "Usage control",
            [
                "Only the inference endpoints that you",
                "allow, never the provider account's",
                "billing, files, fine-tuning or settings.",
            ],
        ),
    ]
    card_h = 218
    for column_x, cards, color, tint in ((left_x, cost, ORANGE, "#FEF3E6"), (right_x, control, NAVY, "#EDF0F7")):
        for index, (icon, title, body) in enumerate(cards):
            y = 134 + index * (card_h + 18)
            svg.add(f'<rect x="{column_x}" y="{y}" width="{column_w}" height="{card_h}" rx="14" fill="{tint}"/>')
            icon_disc(svg, column_x + 72, y + 72, icon, color, r=40)
            text(svg, column_x + 136, y + 66, title, size=26, weight=700)
            lines(svg, column_x + 136, y + 104, body, size=17.5, leading=27)

    wide = [
        (
            "funnel",
            TEAL,
            "#E3F3F1",
            "Guardrails and content moderation",
            [
                "One set of organization-wide rules screens every prompt on its way to a provider,",
                "and every answer on its way back, whichever provider or model a team uses.",
            ],
        ),
        (
            "document",
            BLUE,
            "#E6EEFB",
            "Audit trail",
            [
                "Every request, refused ones included, is kept in the Smarter Journal, with who sent it",
                "and when, and by default the prompt and the answer word for word.",
            ],
        ),
    ]
    for index, (icon, color, tint, title, body) in enumerate(wide):
        y = 844 + index * 170
        width = column_w * 2 + gap
        svg.add(f'<rect x="{left_x}" y="{y}" width="{width}" height="152" rx="14" fill="{tint}"/>')
        icon_disc(svg, left_x + 72, y + 76, icon, color, r=40)
        text(svg, left_x + 136, y + 56, title, size=26, weight=700)
        lines(svg, left_x + 136, y + 94, body, size=17.5, leading=27)
    svg.save("controls")


def budgets():
    """Sample budgets against spending, one of them at its limit."""
    svg = Svg(
        1200,
        520,
        "Monthly LLM budget against actual spend, by team",
        "Sample figures. Marketing has spent 1,240 of 2,000 dollars, Support 4,400 of 5,000, Finance 340 of 1,000, "
        "and Engineering has reached its limit: its requests are refused until next month, or until its budget is "
        "raised.",
    )
    text(svg, 55, 75, "Monthly LLM budget against actual spend, by team", size=30, weight=700)
    text(svg, 55, 110, "Sample figures", size=17, fill=INK2)
    rows = [
        ("Marketing", ORANGE, 1240, 2000),
        ("Support", TEAL, 4400, 5000),
        ("Finance", YELLOW, 340, 1000),
        ("Engineering", BLUE, 3000, 3000),
    ]
    bar_x = 290
    bar_w = 610
    for index, (team, color, spent, limit) in enumerate(rows):
        y = 165 + index * 82
        text(svg, 55, y + 30, team, size=22, weight=700)
        svg.add(f'<rect x="{bar_x}" y="{y + 6}" width="{bar_w}" height="34" rx="17" fill="{GREY_LINE}"/>')
        filled = bar_w * spent / limit
        svg.add(f'<rect x="{bar_x}" y="{y + 6}" width="{filled:.1f}" height="34" rx="17" fill="{color}"/>')
        if spent >= limit:
            text(svg, 1145, y + 31, "Limit reached", size=21, weight=700, fill=RED, anchor="end")
        else:
            text(svg, 1145, y + 31, f"${spent:,} of ${limit:,}", size=21, anchor="end")
    text(
        svg,
        bar_x,
        490,
        "Engineering's requests get 402 Payment Required until next month, or until someone raises its budget.",
        size=16,
        fill=INK2,
    )
    svg.save("budgets")


def platform_layers():
    """The layers of the platform that are built on the Proxy."""
    svg = Svg(
        1200,
        800,
        "Everything above the Proxy inherits its controls",
        "Five stacked layers, with the Proxy at the base. From the bottom: the Proxy and governance (keys, "
        "budgets, usage, access and audit); Guardrails (personal data, leaked secrets, prompt injection); "
        "knowledge and tools (APIs, SQL, web search, MCP and your documents); LLMClients (chat applications that "
        "pair any model with tools); Orchestrators (multi-agent workflows across applications).",
    )
    layers = [
        ("Proxy and governance", "Keys, budgets, usage, access and audit", ("#2D3D63", "#1C2A4A", "#131D35")),
        ("Guardrails", "Personal data, leaked secrets, prompt injection", ("#F7931E", "#D9780F", "#B5620B")),
        ("Knowledge and tools", "APIs, SQL, web search, MCP and your documents", ("#1DB5B0", "#14918D", "#0F7572")),
        ("LLMClients", "Chat applications that pair any model with tools", ("#3F7BEE", "#2C63D0", "#2050B0")),
        ("Orchestrators", "Multi-agent workflows across applications", ("#FFC633", "#E0A915", "#C08F0C")),
    ]
    center_x = 340
    half_w = 220
    half_h = 88
    depth = 30
    spacing = 108
    base_y = 610
    svg.add(f'<ellipse cx="{center_x}" cy="{base_y + half_h + depth + 26}" rx="250" ry="30" fill="{GREY_LINE}"/>')
    for index, (title, detail, (top, left_side, right_side)) in enumerate(layers):
        cy = base_y - index * spacing
        north = (center_x, cy - half_h)
        east = (center_x + half_w, cy)
        south = (center_x, cy + half_h)
        west = (center_x - half_w, cy)
        svg.add(
            f'<polygon points="{west[0]},{west[1]} {south[0]},{south[1]} {south[0]},{south[1] + depth} '
            f'{west[0]},{west[1] + depth}" fill="{left_side}"/>'
        )
        svg.add(
            f'<polygon points="{south[0]},{south[1]} {east[0]},{east[1]} {east[0]},{east[1] + depth} '
            f'{south[0]},{south[1] + depth}" fill="{right_side}"/>'
        )
        svg.add(
            f'<polygon points="{north[0]},{north[1]} {east[0]},{east[1]} {south[0]},{south[1]} '
            f'{west[0]},{west[1]}" fill="{top}"/>'
        )
        label_y = cy + 12
        svg.add(f'<circle cx="{east[0] + 22}" cy="{label_y}" r="5" fill="{NAVY}"/>')
        svg.add(
            f'<line x1="{east[0] + 22}" y1="{label_y}" x2="{east[0] + 80}" y2="{label_y}" stroke="#97A1B3" '
            f'stroke-width="2"/>'
        )
        text(svg, east[0] + 100, label_y - 4, title, size=28, weight=700)
        text(svg, east[0] + 100, label_y + 28, detail, size=18, fill=INK2)
    svg.save("platform-layers")


if __name__ == "__main__":
    one_route()
    six_steps()
    controls()
    budgets()
    platform_layers()
