"""
The architecture diagram: how Smarter draws an app as an image in the app's repository.

A README is easier to understand with a picture of the app. Smarter draws ``docs/ARCHITECTURE.svg``, an image that shows
one card for each resource, with a line from each resource to the resources that it uses. A user, a colleague, or a
visitor on GitHub sees at a glance what the app is built from.

**How it works**

When a manifest or the app's name changes, Smarter sends the ``app_manifests_changed`` signal, and the signal's receiver
calls :func:`save_architecture`:

1. :func:`plan_of_project` loads the app's manifests from the database, as an
   :class:`~smarter.apps.frontoffice.appbuilder.architecture.plan.AppPlan`, which builds the tree of resources.
2. :func:`draw` converts the tree to SVG. :func:`rows_of` arranges the resources from top to bottom, and :func:`card`
   draws each one.
3. :func:`save_architecture` saves the image as a file of the project, if the image has changed.

The receiver runs in the same database transaction as the change, so the image always matches the manifests.

**What the image omits**

The image can be published wherever the manifests can. It contains only what the manifests say, and omits the owners of
the resources, the addresses that the platform assigns, and whether the app is deployed. The same manifests always
produce the same image, so git reports a change to the image only when the app has changed.

An image has at most :data:`MAXIMUM_ROWS` cards. A note below the cards gives the number of resources that were left
out. The image has a background of its own, so that it is legible in GitHub's light and dark themes.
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
"""The accent color of the app, its LLMClients and its Orchestrators."""

VIOLET = "#7239ea"
"""The accent color of Providers, MCPClients, Vectorsearches and Vectorstores."""

GREEN = "#17a35b"
"""The accent color of plugins and Extensions."""

AMBER = "#d99a00"
"""The accent color of connections, Databases and FileStores."""

RED = "#e0355f"
"""The accent color of Secrets."""

GRAY = "#78829d"
"""The accent color of every kind that :data:`COLORS` does not list."""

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
"""The accent color of the cards of each kind.

Every other kind, including the infrastructure that Smarter creates, is gray.
"""

MAXIMUM_ROWS = 120
"""The maximum number of cards in the image.

Any further resources are summarized in a note.

The limit keeps the file well below the maximum size of a project file.
"""

MARGIN = 28
"""The space around the drawing, in pixels."""

INDENT = 34
"""The distance, in pixels, by which a card is indented from the card of its parent."""

CARD_WIDTH = 400
"""The width of a card, in pixels."""

CARD_HEIGHT = 50
"""The height of a card, in pixels."""

ROW_HEIGHT = 62
"""The distance between the tops of two consecutive cards, in pixels."""

MAXIMUM_LETTERS = 46
"""The maximum number of characters of text in a card.

Longer text is truncated.
"""

STYLE = (
    "text{font-family:Inter,'Helvetica Neue',Arial,sans-serif}"
    ".k{font-size:10px;font-weight:600;letter-spacing:.5px}"
    ".n{font-size:14px;font-weight:700;fill:#252f4a}"
    ".t{font-size:13px;fill:#4b5675}"
    ".c{fill:#fff;stroke:#dbdfe9}"
    ".l{fill:none;stroke:#c4cada;stroke-width:2}"
)
"""The image's CSS.

The class names are short to minimize the size of the file.
"""


@dataclass(frozen=True)
class Row:
    """
    One card of the image, and its position in the tree.

    :func:`rows_of` creates a :class:`Row` for each node of the tree. ``depth`` determines how far the card is indented,
    and ``parent`` identifies the card to which :func:`card` draws the connecting line.
    """

    node: PlanNode
    depth: int
    parent: int
    """The index of the row of the parent card, or -1 for the root."""


def rows_of(root: PlanNode) -> list[Row]:
    """
    Flatten a tree into rows, from the top of the image to the bottom.

    :param root: The root of the tree.
    :returns: The rows, in depth-first order, so that each row follows its parent.
    """
    rows: list[Row] = []

    def add(node: PlanNode, depth: int, parent: int) -> None:
        """
        Append the row of a node, and then the rows of its descendants.

        :param node: The node.
        :param depth: The node's distance from the root.
        :param parent: The index of its parent's row, or -1 for the root.
        """
        position = len(rows)
        rows.append(Row(node=node, depth=depth, parent=parent))
        for child in node.children:
            add(child, depth + 1, position)

    add(root, 0, -1)
    return rows


def shown_text(text: str) -> str:
    """
    Prepare text for display in a card.

    :param text: The text, which may be arbitrary user input, such as the app's name.
    :returns: The text without unprintable characters, truncated to :data:`MAXIMUM_LETTERS`, and escaped for XML.
    """
    printable = "".join(letter for letter in text if letter.isprintable())
    if len(printable) > MAXIMUM_LETTERS:
        printable = printable[: MAXIMUM_LETTERS - 1] + "…"
    return escape(printable)


def card(row: Row, position: int) -> list[str]:
    """
    Draw a card, and the line that connects it to its parent.

    :param row: The row to draw.
    :param position: The row's index, counting from the top of the image.
    :returns: The SVG elements.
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
    Render a tree as an SVG document.

    :param root: The root of the tree, which represents the app.
    :returns: The SVG document. The output is deterministic: the same tree always produces the same document.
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
    Load a project's manifests.

    :param project: The project.
    :returns: A plan from which the project's resource tree can be built.
    """
    manifests = []
    for file in AppFile.objects.filter(project=project, is_deleted=False).exclude(kind="").order_by("path"):
        identity = ManifestIdentity(kind=file.kind, name=file.name)
        manifests.append(planned_manifest(file.path, identity, file.content))
    return AppPlan(project.name, manifests)


def save_architecture(project: AppProject) -> bool:
    """
    Regenerate a project's ``docs/ARCHITECTURE.svg`` if its manifests or its name have changed.

    The updated image is copied to a connected folder by the next synchronization, like any other file that changes on
    the platform. Sends :data:`~smarter.apps.frontoffice.appbuilder.signals.app_architecture_drawn` if the image
    changed.

    :param project: The project, whose row the caller has locked in the current transaction.
    :returns: True if the image changed.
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
