#!/usr/bin/env python3
"""
Draw docs/source/_static/account-permissions.svg, which explains accounts to a new staff user.

Usage: account-permissions-diagram.py [output folder]   (default: docs/source/_static, from the repository root)

It is at the top of docs/source/smarter-platform/system-administration/accounts-and-access/account-management.rst, and
shows the same organization twice: what a staff user may change in each account
(smarter.apps.core.account.api.web.account_editor), and whose resources each account can use
(smarter.apps.core.account.hierarchy.sharing.readable_account_ids()). Keep it true when either rule changes, and
few-worded: it is read by people on their first day. Run the script, and render the result to check it:
rsvg-convert -w 1200 <svg> -o <scratchpad>/account-permissions.png.

It draws with the functions of case-study-diagrams.py, loaded from beside this file, so that the diagrams share one
look and one copy of their drawing code.
"""

import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(HERE, "../../.."))
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else os.path.join(REPO_ROOT, "docs/source/_static")

CARD_WIDTH = 350
CARD_HEIGHT = 118
LEFT = 50
CENTER = 425
RIGHT = 800


def load_deck():
    """Return the case-study-diagrams.py module, whose name isn't importable, writing to this script's folder."""
    path = os.path.join(HERE, "case-study-diagrams.py")
    spec = importlib.util.spec_from_file_location("case_study_diagrams", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    # it reads its output folder from sys.argv when it loads, so it is given ours.
    saved_argv = sys.argv
    sys.argv = [path, OUT_DIR]
    try:
        spec.loader.exec_module(module)
    finally:
        sys.argv = saved_argv
    return module


deck = load_deck()
deck.ICONS["eye"] = (
    '<path d="M2 12s3.6-6.5 10-6.5S22 12 22 12s-3.6 6.5-10 6.5S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>'
)
deck.ICONS["pencil"] = '<path d="M4 20l1-4.5L16.5 4a2.1 2.1 0 0 1 3 3L8 18.5z"/><path d="M14.5 6l3 3"/>'
deck.ICONS["switch"] = '<rect x="2" y="6.5" width="20" height="11" rx="5.5"/><circle cx="7.5" cy="12" r="2.2"/>'


def account(svg, x, y, name, icon, color, rows):
    """An account's card: its name, then two short lines, the first in the card's color."""
    deck.card(svg, x, y, CARD_WIDTH, CARD_HEIGHT, accent=color)
    deck.chip(svg, x + 20, y + 33, icon, color)
    deck.text(svg, x + 88, y + 38, name, size=20, weight=700)
    deck.text(svg, x + 88, y + 66, rows[0], size=17, weight=600, fill=color)
    deck.text(svg, x + 88, y + 92, rows[1], size=16, fill=deck.INK2)


def tree(svg, top):
    """The lines of the organization, whose first row of cards starts at ``top``.

    Returns the rows' positions.
    """
    rows = [top + i * (CARD_HEIGHT + 46) for i in range(4)]
    middle = CARD_WIDTH / 2
    bottom = [y + CARD_HEIGHT for y in rows]
    deck.curve(svg, CENTER + middle, bottom[0], CENTER + middle, rows[1])
    deck.curve(svg, CENTER + middle, bottom[0], RIGHT + middle, rows[1], vertical=True)
    for x in (LEFT, CENTER, RIGHT):
        deck.curve(svg, CENTER + middle, bottom[1], x + middle, rows[2], vertical=True)
    deck.curve(svg, RIGHT + middle, bottom[2], RIGHT + middle, rows[3])
    return rows


def heading(svg, y, number, title, subtitle):
    """One half's number, title and subtitle."""
    svg.add(f'<circle cx="72" cy="{y - 10}" r="22" fill="{deck.AMBER}"/>')
    deck.text(svg, 72, y - 2, number, size=24, weight=700, fill="#1A1C24", anchor="middle")
    deck.text(svg, 110, y, title, size=30, weight=700, spacing="-0.6")
    deck.text(svg, 110, y + 30, subtitle, size=18, fill=deck.INK2)


def account_permissions():
    """The whole diagram: what you may change, whose resources an account can use, and three rules."""
    svg = deck.canvas(
        1200,
        1960,
        "How accounts work, for a staff user: which accounts you can change, and whose resources each account can use",
        "Accounts for staff users",
        deck.BLUE,
        "What you control, and what is shared.",
        "Example: you are a staff user. You belong to Stackademy Corp, and to the IT department under it.",
    )

    heading(svg, 232, "1", "Which accounts can you change?", "Only those under your own account. Never your own.")
    first, second, third, fourth = tree(svg, 296)
    account(svg, CENTER, first, "Smarter", "lock", deck.RED, ["You can't open it", "The top of every tree"])
    account(svg, CENTER, second, "Stackademy Corp", "eye", deck.BLUE, ["Read-only", "Your own account"])
    account(svg, RIGHT, second, "Pixel Forge Studios", "lock", deck.RED, ["You can't open it", "Another company"])
    account(svg, LEFT, third, "IT", "pencil", deck.GREEN, ["You can change it", "You belong to it too"])
    only = ["Only the sharing switch", "You don't belong to it"]
    account(svg, CENTER, third, "Accounting", "switch", deck.AMBER, only)
    account(svg, RIGHT, third, "HR", "switch", deck.AMBER, only)
    account(svg, RIGHT, fourth, "HR Recruiting", "switch", deck.AMBER, only)
    deck.card(svg, LEFT, fourth, CARD_WIDTH + CENTER - LEFT, CARD_HEIGHT, tint=deck.GREEN)
    deck.text(svg, LEFT + 28, fourth + 36, "In IT, you can change", size=17, weight=700, fill=deck.GREEN)
    deck.text(svg, LEFT + 28, fourth + 64, "its name, regional settings, contact details, who it shares with,", size=17)
    deck.text(svg, LEFT + 28, fourth + 89, "and its sharing switch. Moving or closing it takes a superuser.", size=17)

    heading(
        svg,
        1022,
        "2",
        "Whose resources can each account use?",
        "IT shares with the whole company. You turned HR's sharing switch off.",
    )
    first, second, third, fourth = tree(svg, 1086)
    top = third - 18
    svg.add(
        f'<rect x="{RIGHT - 18}" y="{top}" width="{CARD_WIDTH + 36}" height="{fourth + CARD_HEIGHT + 18 - top}" '
        f'rx="24" fill="{deck.RED}" fill-opacity="0.06" stroke="{deck.RED}" stroke-width="2.4" stroke-dasharray="9 7"/>'
    )
    account(svg, CENTER, first, "Smarter", "check", deck.GREEN, ["Shares with everyone", "Nobody can turn this off"])
    account(svg, CENTER, second, "Stackademy Corp", "check", deck.BLUE, ["Uses Smarter's and IT's", "and its own"])
    account(svg, RIGHT, second, "Pixel Forge Studios", "check", deck.BLUE, ["Uses Smarter's", "and its own"])
    account(svg, LEFT, third, "IT", "network", deck.GREEN, ["Shares with the company", "and uses Smarter's"])
    account(svg, CENTER, third, "Accounting", "check", deck.BLUE, ["Uses Smarter's and IT's", "and its own"])
    account(svg, RIGHT, third, "HR", "switch", deck.RED, ["Can't use IT's", "Uses Smarter's and its own"])
    account(svg, RIGHT, fourth, "HR Recruiting", "switch", deck.RED, ["Can't use IT's either", "It is under HR"])
    deck.card(svg, LEFT, fourth, CARD_WIDTH + CENTER - LEFT - 18, CARD_HEIGHT, tint=deck.RED)
    deck.text(svg, LEFT + 28, fourth + 36, "The sharing switch", size=17, weight=700, fill=deck.RED)
    deck.text(
        svg, LEFT + 28, fourth + 64, "“Can use resources shared by other accounts.” When it is off, nothing", size=17
    )
    deck.text(svg, LEFT + 28, fourth + 89, "shared from outside the dashed line gets in, except Smarter's.", size=17)

    rules = [
        (
            "Set from above",
            ["Staff of an account above, or a", "superuser, change an account.", "Belonging to it isn't enough."],
        ),
        (
            "Sharing means using",
            ["Whoever can use a shared resource", "still can't change it. Only its own", "account's people can."],
        ),
        (
            "Sharing goes down",
            [
                "A company doesn't see what its",
                "departments own, unless they share",
                "it, or the person belongs to both.",
            ],
        ),
    ]
    for x, (title, rows) in zip((LEFT, CENTER, RIGHT), rules):
        deck.card(svg, x, 1780, CARD_WIDTH, 138, accent=deck.PURPLE)
        deck.text(svg, x + 24, 1816, title, size=20, weight=700, fill=deck.PURPLE)
        deck.lines(svg, x + 24, 1846, rows, size=17, leading=25, fill=deck.INK)
    svg.save("account-permissions")


if __name__ == "__main__":
    os.makedirs(OUT_DIR, exist_ok=True)
    account_permissions()
