#!/usr/bin/env python3
"""
Draw the images of the email that brings a student their API key.

The email is ``smarter/smarter/templates/account/email/api-key.html``. Gmail shows no SVG, so each image is drawn as an
SVG and converted to a PNG with ``rsvg-convert`` (``brew install librsvg``), at twice the size that the email shows it.

The two terminal windows show what the ``smarter`` command prints, with made-up values. Update them when its output
changes. The images hold no words but the command's, so that one set serves every language.

Usage: ``python3 scripts/api_key_email_images.py``
"""

import subprocess  # nosec
import sys
from pathlib import Path
from xml.sax.saxutils import escape

IMAGES_FOLDER = Path(__file__).resolve().parent.parent / "smarter/smarter/static/assets/media/email"

DARK = "#1E1E2D"
TITLE_BAR = "#2B2B40"
PINK = "#F1416C"
WHITE = "#FFFFFF"
GRAY = "#B5B5C3"
GREEN = "#50CD89"
YELLOW = "#FFC700"
PALE = "#F5F8FA"
LINE = "#D5D9E2"

LINE_HEIGHT = 24
"""The height of a terminal's line, in pixels."""

# a line of a terminal: its color, and its text.
CONFIGURE_LINES = [
    ("command", "smarter configure --root_domain platform.example.com --acc"),
    (WHITE, "ount_number 1234-5678-9012 --api_key 0123456789abcdef01234567"),
    (WHITE, "89abcdef0123456789abcdef0123456789abcdef"),
    (GREEN, "root_domain set to platform.example.com"),
    (GREEN, "account_number set to 1234-5678-9012"),
    (GREEN, "api_key set to ********"),
]

WHOAMI_LINES = [
    ("command", "smarter whoami"),
    (GRAY, "{"),
    (GRAY, '  "data": {'),
    (GRAY, '    "account": {'),
    (GREEN, '      "accountNumber": "1234-5678-9012",'),
    (GREEN, '      "companyName": "Introduction to AI",'),
    (GRAY, "      ..."),
    (GRAY, "    },"),
    (GRAY, '    "user": {'),
    (GREEN, '      "email": "alice@example.com",'),
    (GREEN, '      "firstName": "Alice",'),
    (GRAY, "      ..."),
]


def terminal(lines: list[tuple[str, str]]) -> str:
    """
    Draw a terminal window.

    :param lines: Its lines. The color ``command`` is a line that the student types, after a prompt.
    :returns: The SVG.
    """
    width = 620
    height = 36 + 20 + len(lines) * LINE_HEIGHT + 12
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect width="{width}" height="{height}" rx="10" fill="{DARK}"/>',
        # the title bar: rounded at the top, and squared at the bottom by the second rectangle.
        f'<rect width="{width}" height="36" rx="10" fill="{TITLE_BAR}"/>',
        f'<rect y="20" width="{width}" height="16" fill="{TITLE_BAR}"/>',
    ]
    for x, color in ((22, PINK), (42, YELLOW), (62, GREEN)):
        parts.append(f'<circle cx="{x}" cy="18" r="6" fill="{color}"/>')
    for number, (color, text) in enumerate(lines):
        y = 36 + 20 + number * LINE_HEIGHT + 14
        x = 20
        if color == "command":
            parts.append(f'<text x="20" y="{y}" {font()} fill="{PINK}">$</text>')
            x = 38
            color = WHITE
        parts.append(f'<text x="{x}" y="{y}" {font()} fill="{color}" xml:space="preserve">{escape(text)}</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def font() -> str:
    """Return the attributes of a terminal's text."""
    return 'font-family="Menlo, Consolas, monospace" font-size="15"'


def badge(x: int, number: int) -> str:
    """
    Draw a step's number, on the corner of its card.

    :param x: The middle of the card.
    :param number: The number.
    :returns: The SVG elements.
    """
    return (
        f'<circle cx="{x - 62}" cy="28" r="17" fill="{PINK}"/>'
        f'<text x="{x - 62}" y="34" text-anchor="middle" font-family="Arial, Helvetica, sans-serif" font-size="17" '
        f'font-weight="700" fill="{WHITE}">{number}</text>'
    )


def steps() -> str:
    """
    Draw the three steps, without words: download the command, put the key in it, and see that it works.

    :returns: The SVG.
    """
    width, height = 620, 180
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect width="{width}" height="{height}" fill="{WHITE}"/>',
    ]
    for x in (100, 310, 520):
        parts.append(f'<rect x="{x - 70}" y="20" width="140" height="140" rx="16" fill="{PALE}" stroke="{LINE}"/>')
    # the arrows between the cards.
    for x in (182, 392):
        parts.append(
            f'<path d="M{x} 90 h40 m-10 -9 l10 9 l-10 9" fill="none" stroke="{PINK}" stroke-width="3" '
            'stroke-linecap="round" stroke-linejoin="round"/>'
        )
    # step 1: an arrow into a tray.
    parts.append(
        f'<path d="M100 58 v44 m-17 -17 l17 17 l17 -17 M66 104 v18 h68 v-18" fill="none" stroke="{DARK}" '
        'stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>'
    )
    # step 2: a key.
    parts.append(
        f'<circle cx="285" cy="90" r="19" fill="none" stroke="{DARK}" stroke-width="6"/>'
        f'<path d="M304 90 h46 v15 M334 90 v11" fill="none" stroke="{DARK}" stroke-width="6" stroke-linecap="round" '
        'stroke-linejoin="round"/>'
    )
    # step 3: a check mark in a circle.
    parts.append(
        f'<circle cx="520" cy="90" r="35" fill="{GREEN}"/>'
        f'<path d="M504 91 l12 12 l21 -24" fill="none" stroke="{WHITE}" stroke-width="7" stroke-linecap="round" '
        'stroke-linejoin="round"/>'
    )
    for number, x in enumerate((100, 310, 520), start=1):
        parts.append(badge(x, number))
    parts.append("</svg>")
    return "\n".join(parts)


def write_png(name: str, svg: str) -> None:
    """
    Convert an SVG to a PNG in the emails' images folder.

    :param name: The image's file name, e.g. ``api-key-steps.png``.
    :param svg: The SVG.
    """
    path = IMAGES_FOLDER / name
    # rsvg-convert reads the SVG from its standard input. -w is the PNG's width, twice the drawing's.
    command = ["rsvg-convert", "-w", "1240", "-o", str(path)]
    subprocess.run(command, input=svg.encode("utf-8"), check=True)  # nosec
    print(f"wrote {path}")


def main() -> int:
    """
    Draw the images.

    :returns: The exit code, 0.
    """
    write_png("api-key-steps.png", steps())
    write_png("api-key-configure.png", terminal(CONFIGURE_LINES))
    write_png("api-key-whoami.png", terminal(WHOAMI_LINES))
    return 0


if __name__ == "__main__":
    sys.exit(main())
