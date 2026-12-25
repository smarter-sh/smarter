"""
Draw an app's architecture as ``docs/ARCHITECTURE.svg``: a card for each resource, beneath the one that uses it.

The picture has only what the manifests say, so that it changes only when they do, and is as safe to publish as they are:
no owner, no address and no state of the platform's. It has a background of its own, since GitHub shows it on a light page
or a dark one.
"""

from dataclasses import dataclass
from html import escape

from django.utils import timezone

from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.frontoffice.appbuilder.const import ARCHITECTURE_PATH
from smarter.apps.frontoffice.appbuilder.manifests import ManifestIdentity
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject
from smarter.apps.frontoffice.appbuilder.signals import (
    app_architecture_drawn,
)

from .plan import (
    APP_KIND,
    EXTENSION_KIND,
    PLUGINS,
    AppPlan,
    PlanNode,
    planned_manifest,
)

BLUE = "#1b84ff"
VIOLET = "#7239ea"
GREEN = "#17a35b"
AMBER = "#d99a00"
RED = "#e0355f"
GRAY = "#78829d"

COLORS: dict[str, str] = {
    APP_KIND: BLUE,
    SAMKinds.LLM_CLIENT.value: BLUE,
    SAMKinds.ORCHESTRATOR.value: BLUE,
    SAMKinds.PROVIDER.value: VIOLET,
    SAMKinds.MCP_CLIENT.value: VIOLET,
    SAMKinds.VECTORSEARCH.value: VIOLET,
    SAMKinds.VECTORSTORE.value: VIOLET,
    SAMKinds.SECRET.value: RED,
    SAMKinds.SQL_CONNECTION.value: AMBER,
    SAMKinds.API_CONNECTION.value: AMBER,
    SAMKinds.DATABASE.value: AMBER,
    SAMKinds.FILE_STORE.value: AMBER,
    EXTENSION_KIND: GREEN,
    **{kind: GREEN for kind in PLUGINS},
}
"""The color of each kind's card.

Any other kind's, and that of what Smarter makes, is gray.
"""

MAXIMUM_ROWS = 120
"""The most cards of the picture, which keeps it well below the size at which a folder's file is left alone."""

MARGIN = 28
INDENT = 34
CARD_WIDTH = 400
CARD_HEIGHT = 50
ROW_HEIGHT = 62
MAXIMUM_LETTERS = 46
"""The most characters of a name that fit in a card."""

STYLE = (
    "text{font-family:Inter,'Helvetica Neue',Arial,sans-serif}"
    ".k{font-size:10px;font-weight:600;letter-spacing:.5px}"
    ".n{font-size:14px;font-weight:700;fill:#252f4a}"
    ".t{font-size:13px;fill:#4b5675}"
    ".c{fill:#fff;stroke:#dbdfe9}"
    ".l{fill:none;stroke:#c4cada;stroke-width:2}"
)
"""The picture's style sheet, whose short class names keep the file small."""


@dataclass(frozen=True)
class Row:
    """A card of the picture."""

    node: PlanNode
    depth: int
    parent: int
    """The position of the card above it that uses it, or -1 for the app's own."""


def rows_of(root: PlanNode) -> list[Row]:
    """
    Return a tree's nodes from the top of the picture to the bottom.

    :param root: The tree.
    :returns: The rows, each after the one that uses it.
    """
    rows: list[Row] = []

    def add(node: PlanNode, depth: int, parent: int) -> None:
        position = len(rows)
        rows.append(Row(node=node, depth=depth, parent=parent))
        for child in node.children:
            add(child, depth + 1, position)

    add(root, 0, -1)
    return rows


def shown_text(text: str) -> str:
    """
    Return a text as the picture's XML holds it.

    :param text: The text, e.g. the app's name, which the person chose.
    :returns: Its printable characters, escaped, and shortened to fit in a card.
    """
    printable = "".join(letter for letter in text if letter.isprintable())
    if len(printable) > MAXIMUM_LETTERS:
        printable = printable[: MAXIMUM_LETTERS - 1] + "…"
    return escape(printable)


def card(row: Row, position: int) -> list[str]:
    """
    Draw a card, and the line from the one that uses it.

    :param row: The card's row.
    :param position: Its position from the top.
    :returns: The elements.
    """
    left = MARGIN + row.depth * INDENT
    top = MARGIN + position * ROW_HEIGHT
    middle = top + CARD_HEIGHT // 2
    color = COLORS.get(row.node.kind, GRAY)
    elements = []
    if row.parent >= 0:
        line_left = left - INDENT + 14
        line_top = MARGIN + row.parent * ROW_HEIGHT + CARD_HEIGHT
        elements.append(f'<path class="l" d="M{line_left} {line_top}V{middle}H{left}"/>')
    elements.append(f'<rect class="c" x="{left}" y="{top}" width="{CARD_WIDTH}" height="{CARD_HEIGHT}" rx="8"/>')
    elements.append(f'<rect x="{left}" y="{top + 8}" width="4" height="{CARD_HEIGHT - 16}" rx="2" fill="{color}"/>')
    kind = shown_text(row.node.kind)
    if not row.node.name:
        elements.append(f'<text class="n" x="{left + 18}" y="{middle + 5}">{kind}</text>')
        return elements
    elements.append(f'<text class="k" x="{left + 18}" y="{top + 19}" fill="{color}">{kind.upper()}</text>')
    elements.append(f'<text class="n" x="{left + 18}" y="{top + 38}">{shown_text(row.node.name)}</text>')
    return elements


def draw(root: PlanNode) -> str:
    """
    Draw a tree.

    :param root: The tree, whose root is the app.
    :returns: The SVG, which is the same each time for the same tree.
    """
    rows = rows_of(root)
    drawn = rows[:MAXIMUM_ROWS]
    note = ""
    if len(rows) > len(drawn):
        note = f"And {len(rows) - len(drawn)} more, which App Builder shows in Smarter's web console."
    if len(rows) == 1:
        note = "The app's resources appear here as App Builder writes their manifests."
    deepest = max(row.depth for row in drawn)
    width = 2 * MARGIN + deepest * INDENT + max(CARD_WIDTH, 460)
    height = 2 * MARGIN + len(drawn) * ROW_HEIGHT - (ROW_HEIGHT - CARD_HEIGHT) + (30 if note else 0)
    title = f"The architecture of {shown_text(root.name)}"
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'role="img" aria-label="{title}">',
        "<!-- Smarter draws this file from the manifests in src/, whenever one of them changes. -->",
        f"<title>{title}</title>",
        f"<style>{STYLE}</style>",
        f'<rect width="{width}" height="{height}" rx="12" fill="#f5f6fa"/>',
    ]
    for position, row in enumerate(drawn):
        lines.extend(card(row, position))
    if note:
        lines.append(f'<text class="t" x="{MARGIN}" y="{height - MARGIN + 4}">{note}</text>')
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def plan_of_project(project: AppProject) -> AppPlan:
    """
    Read the manifests of a project.

    :param project: The project.
    :returns: What builds its tree.
    """
    manifests = []
    for file in AppFile.objects.filter(project=project, is_deleted=False).exclude(kind="").order_by("path"):
        identity = ManifestIdentity(kind=file.kind, name=file.name)
        manifests.append(planned_manifest(file.path, identity, file.content))
    return AppPlan(project.name, manifests)


def save_architecture(project: AppProject) -> bool:
    """
    Draw a project's ``docs/ARCHITECTURE.svg`` again, if its manifests or its name changed.

    A connected folder gets it with its next comparison, as any other file that changed here.

    :param project: The project, locked by the caller's transaction.
    :returns: True if the picture changed.
    """
    content = draw(plan_of_project(project).tree())
    file = AppFile.objects.filter(project=project, path=ARCHITECTURE_PATH).first()
    if file is None:
        file = AppFile(project=project, path=ARCHITECTURE_PATH)
    elif file.content == content and not file.is_deleted:
        return False
    file.content = content
    file.is_deleted = False
    file.written_at = timezone.now()
    file.save()
    app_architecture_drawn.send(sender=save_architecture, project_id=project.pk)
    return True


__all__ = ["MAXIMUM_ROWS", "draw", "plan_of_project", "rows_of", "save_architecture", "shown_text"]
