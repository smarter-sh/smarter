#!/usr/bin/env python3
"""
Draw the illustration at the top of docs/source/smarter-resources.rst, docs/source/_static/smarter-resources.svg.

Usage: resource-value-diagram.py [output folder]   (default: docs/source/_static, from the repository root)

It shows what an organization gains when it builds an AI application from Smarter's resources: the application is a
small block, described in App Builder or in a few manifests, and it stands on nine capabilities that the platform
already has. Each capability names the SAM kinds that provide it, so the picture is also a map of the resources. The
band below them is the web console's Reports page, which covers all of them, and names its sections.

The page shows it at about 60% of its size, near the top, so keep it wider than it is tall and its words few. Edit
BENEFITS or REPORT_SECTIONS, run the script, and render the result to check it:
rsvg-convert -w 1500 docs/source/_static/smarter-resources.svg -o <scratchpad>/smarter-resources.png.
"""

import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(HERE, "../../.."))

# proxy-diagrams.py has the drawing functions, the icons and the colors. Its name has a hyphen, so an import statement can't load it.
_spec = importlib.util.spec_from_file_location("proxy_diagrams", os.path.join(HERE, "proxy-diagrams.py"))
assert _spec is not None and _spec.loader is not None
draw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(draw)
draw.OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else os.path.join(REPO_ROOT, "docs/source/_static")

# (icon, color, title, two lines of text, SAM kinds). One row each for control, protection and delivery.
BENEFITS = [
    (
        "merge",
        draw.ORANGE,
        "One Proxy for all your AI",
        ["Every team, every vendor, and the", "AI apps that you already run"],
        "Proxy · Provider",
    ),
    (
        "gauge",
        draw.ORANGE,
        "Budgets that hold",
        ["Limits by team, person or app.", "At the limit, spending stops"],
        "Budget",
    ),
    (
        "document",
        draw.ORANGE,
        "A complete audit trail",
        ["Every prompt and answer, with", "who sent it and what it cost"],
        "Prompt",
    ),
    (
        "shield",
        draw.TEAL,
        "Guardrails, in and out",
        ["Screen prompts, tools and answers", "for leaks and prompt injection"],
        "Guardrail",
    ),
    (
        "lock",
        draw.TEAL,
        "Security at every layer",
        ["Encrypted credentials, isolated", "tools, least privilege throughout"],
        "Secret · SmarterAuthToken",
    ),
    (
        "tree",
        draw.TEAL,
        "Your organization chart",
        ["Companies, departments, teams and", "classes, each with its own access"],
        "Account · User",
    ),
    (
        "database",
        draw.BLUE,
        "Your data and systems",
        ["Databases, APIs and documents,", "ready for your AI to use"],
        "SqlPlugin · ApiPlugin · Vectorstore",
    ),
    (
        "globe",
        draw.BLUE,
        "Ready for its users",
        ["A chat window, a web address and", "a certificate, set up for you"],
        "LLMClient · CustomDomain",
    ),
    (
        "growth",
        draw.BLUE,
        "Scales with demand",
        ["Kubernetes adds capacity as you", "grow. Host your own models too"],
        "LLMHost · LLMHostCompute",
    ),
]


# The sections of the web console's Reports page, in the two rows that the band shows them in.
REPORT_SECTIONS = [["Costs", "Security", "People"], ["Applications and tools", "Health"]]


def application(svg):
    """The block at the top: what the organization describes itself."""
    svg.add(
        f'<rect x="150" y="6" width="900" height="146" rx="16" fill="#FFFFFF" stroke="{draw.ORANGE}" stroke-width="5"/>'
    )
    draw.icon_disc(svg, 216, 79, "chat", draw.ORANGE, r=38)
    draw.text(svg, 278, 64, "You describe your application", size=30, weight=700)
    draw.lines(svg, 278, 96, ["in a conversation with App Builder,", "or in a few YAML manifests"], size=20, leading=27)
    svg.add(f'<rect x="742" y="24" width="290" height="110" rx="10" fill="{draw.PAPER}"/>')
    manifest = ["kind: LLMClient", "metadata:", "  name: course_advisor"]
    for index, line in enumerate(manifest):
        draw.mono(svg, 762, 56 + index * 29, line, 18.5, draw.NAVY)


def benefit(svg, x, y, width, height, item):
    """One capability: an icon, a title, two lines of text, and the SAM kinds behind it."""
    icon, color, title, body, kinds = item
    svg.add(f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="12" fill="#FFFFFF"/>')
    draw.icon_disc(svg, x + 40, y + 36, icon, color, r=22)
    draw.text(svg, x + 74, y + 44, title, size=22.5, weight=700)
    draw.lines(svg, x + 20, y + 83, body, size=19, leading=25)
    draw.mono(svg, x + 20, y + 138, kinds, 16, "#2558BF")


def reports(svg, x, y, width, height):
    """The band below the capabilities: the reports on all of them."""
    svg.add(f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="12" fill="#FFFFFF"/>')
    draw.icon_disc(svg, x + 52, y + height / 2, "bars", draw.RED, r=32)
    draw.text(svg, x + 104, y + 44, "Reports on all of it", size=27, weight=700)
    draw.lines(svg, x + 104, y + 73, ["Who uses what, how much, and what it costs"], size=19)
    # the sections, each in a rounded label
    left = x + 548
    label_height = 34
    for row, sections in enumerate(REPORT_SECTIONS):
        label_x = left
        label_y = y + 12 + row * (label_height + 8)
        for section in sections:
            label_width = 32 + len(section) * 9.6
            svg.add(
                f'<rect x="{label_x:.0f}" y="{label_y}" width="{label_width:.0f}" height="{label_height}" '
                f'rx="{label_height / 2:.0f}" fill="{draw.PAPER}"/>'
            )
            middle = label_x + label_width / 2
            draw.text(svg, f"{middle:.0f}", label_y + 23, section, size=18, weight=600, anchor="middle")
            label_x += label_width + 10
    # a small bar chart, one color per row of capabilities
    bars = [(30, draw.ORANGE), (46, draw.TEAL), (38, draw.BLUE), (58, draw.ORANGE), (50, draw.TEAL), (70, draw.BLUE)]
    chart_x = x + width - 204
    baseline = y + height - 14
    for index, (bar_height, color) in enumerate(bars):
        svg.add(
            f'<rect x="{chart_x + index * 30}" y="{baseline - bar_height}" width="20" height="{bar_height}" '
            f'rx="3" fill="{color}"/>'
        )
    svg.add(f'<rect x="{chart_x - 6}" y="{baseline}" width="182" height="2" fill="#97A1B3"/>')


def smarter_resources():
    """An application of a few manifests, standing on what the platform already has."""
    capabilities = "; ".join(f"{title} ({kinds}): {' '.join(body)}" for _, _, title, body, kinds in BENEFITS)
    svg = draw.Svg(
        1200,
        870,
        "You describe the application, and Smarter provides the rest",
        "A small block, your application, described in a conversation with App Builder or in a few YAML manifests, "
        f"stands on a much larger one: what every application gets from the platform. {capabilities}. Below them, "
        "reports on all of it: who uses what, how much, and what it costs, in the sections Costs, Security, People, "
        "Applications and tools, and Health.",
    )
    application(svg)
    svg.add(f'<rect x="0" y="172" width="1200" height="698" rx="18" fill="{draw.NAVY}"/>')
    # three posts join the block to its foundation
    for post_x in (300, 600, 900):
        svg.add(f'<rect x="{post_x - 7}" y="152" width="14" height="24" fill="{draw.ORANGE}"/>')
    draw.text(
        svg,
        600,
        215,
        "Smarter provides the rest, for every application",
        size=28,
        weight=700,
        fill="#FFFFFF",
        anchor="middle",
    )
    width = 374
    height = 156
    gap = 14
    for index, item in enumerate(BENEFITS):
        row, column = divmod(index, 3)
        x = 24 + column * (width + gap)
        y = 236 + row * (height + gap)
        benefit(svg, x, y, width, height, item)
    reports(svg, 24, 236 + 3 * (height + gap), 1150, 100)
    svg.save("smarter-resources")


if __name__ == "__main__":
    smarter_resources()
