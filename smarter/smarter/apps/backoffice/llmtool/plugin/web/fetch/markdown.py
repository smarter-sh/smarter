"""
Converts an HTML page to Markdown for the LLM.

:func:`html_to_markdown` leaves out what isn't content, e.g. scripts, forms and navigation, and renders each tag that
remains with a function of its own.
"""

import re
from typing import Callable, Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Comment
from bs4.element import NavigableString, Tag

REMOVED_TAGS = (
    "script",
    "style",
    "noscript",
    "template",
    "iframe",
    "frame",
    "svg",
    "canvas",
    "form",
    "button",
    "input",
    "select",
    "textarea",
    "object",
    "embed",
    "video",
    "audio",
    "picture",
    "source",
    "link",
    "meta",
    "head",
)
"""The tags that are left out, with everything in them."""


BOILERPLATE_TAGS = ("nav", "header", "footer", "aside")
"""The tags around a page's content, e.g. its navigation."""


BLOCK_TAGS = (
    "p",
    "div",
    "section",
    "article",
    "main",
    "body",
    "html",
    "figure",
    "figcaption",
    "address",
    "details",
    "summary",
    "dl",
    "dt",
    "dd",
    "center",
)
"""The tags that are rendered as paragraphs."""


HEADINGS = {f"h{level}": level for level in range(1, 7)}
"""The heading tags, ``h1`` to ``h6``, and their levels."""


def collapse_whitespace(text: str) -> str:
    """
    Collapse runs of whitespace to single spaces.

    :param text: The text.
    :returns: The text, on one line.
    """
    return re.sub(r"\s+", " ", text)


def _render_children(node: Tag, base_url: str, list_depth: int) -> str:
    """
    Render the children of an HTML tag as Markdown, one after another.

    :param node: The tag.
    :param base_url: The page's URL, to make links absolute.
    :param list_depth: How deeply the children are nested in lists, to indent list items.
    :returns: The Markdown.
    """
    return "".join(render(child, base_url, list_depth) for child in node.children)


def _render_heading(node: Tag, name: str, base_url: str, list_depth: int) -> str:
    """
    Render an ``h1`` to ``h6`` tag as a Markdown heading, e.g. ``## Release notes``.

    :param node: The tag.
    :param name: The tag's lower case name.
    :param base_url: The page's URL.
    :param list_depth: How deeply the tag is nested in lists.
    :returns: The heading, or an empty string if the tag has no text.
    """
    text = collapse_whitespace(node.get_text(" ")).strip()
    return f"\n\n{'#' * HEADINGS[name]} {text}\n\n" if text else ""


def _render_line_break(node: Tag, name: str, base_url: str, list_depth: int) -> str:
    """
    Render a ``br`` tag as a newline.

    :param node: The tag.
    :param name: The tag's lower case name.
    :param base_url: The page's URL.
    :param list_depth: How deeply the tag is nested in lists.
    :returns: A newline.
    """
    return "\n"


def _render_horizontal_rule(node: Tag, name: str, base_url: str, list_depth: int) -> str:
    """
    Render an ``hr`` tag as a Markdown horizontal rule, ``---``.

    :param node: The tag.
    :param name: The tag's lower case name.
    :param base_url: The page's URL.
    :param list_depth: How deeply the tag is nested in lists.
    :returns: The horizontal rule.
    """
    return "\n\n---\n\n"


def _render_preformatted(node: Tag, name: str, base_url: str, list_depth: int) -> str:
    """
    Render a ``pre`` tag as a Markdown code block.

    :param node: The tag.
    :param name: The tag's lower case name.
    :param base_url: The page's URL.
    :param list_depth: How deeply the tag is nested in lists.
    :returns: The code block, or an empty string if the tag has no text.
    """
    text = node.get_text().strip("\n")
    return f"\n\n```\n{text}\n```\n\n" if text.strip() else ""


def _render_code(node: Tag, name: str, base_url: str, list_depth: int) -> str:
    """
    Render a ``code`` tag as Markdown inline code, in backticks.

    :param node: The tag.
    :param name: The tag's lower case name.
    :param base_url: The page's URL.
    :param list_depth: How deeply the tag is nested in lists.
    :returns: The inline code, or an empty string if the tag has no text.
    """
    text = node.get_text()
    return f"`{text}`" if text.strip() else ""


def _render_bold(node: Tag, name: str, base_url: str, list_depth: int) -> str:
    """
    Render a ``strong`` or ``b`` tag as Markdown bold text, in ``**``.

    :param node: The tag.
    :param name: The tag's lower case name.
    :param base_url: The page's URL, to make links absolute.
    :param list_depth: How deeply the tag is nested in lists.
    :returns: The bold text, or an empty string if the tag has no text.
    """
    text = _render_children(node, base_url, list_depth).strip()
    return f"**{text}**" if text else ""


def _render_italic(node: Tag, name: str, base_url: str, list_depth: int) -> str:
    """
    Render an ``em`` or ``i`` tag as Markdown italic text, in ``*``.

    :param node: The tag.
    :param name: The tag's lower case name.
    :param base_url: The page's URL, to make links absolute.
    :param list_depth: How deeply the tag is nested in lists.
    :returns: The italic text, or an empty string if the tag has no text.
    """
    text = _render_children(node, base_url, list_depth).strip()
    return f"*{text}*" if text else ""


def _render_link(node: Tag, name: str, base_url: str, list_depth: int) -> str:
    """
    Render an ``a`` tag as a Markdown link, ``[text](url)``, with an absolute http(s) url.

    :param node: The tag.
    :param name: The tag's lower case name.
    :param base_url: The page's URL, to make the link absolute.
    :param list_depth: How deeply the tag is nested in lists.
    :returns: The link, or only its text if its ``href`` is missing, a ``#`` anchor, or not http(s).
    """
    text = _render_children(node, base_url, list_depth).strip()
    href = node.get("href")
    if isinstance(href, str) and href.strip() and not href.strip().startswith("#"):
        absolute = urljoin(base_url, href.strip())
        if urlparse(absolute).scheme in ("http", "https"):
            return f"[{text or absolute}]({absolute})"
    return text


def _render_image(node: Tag, name: str, base_url: str, list_depth: int) -> str:
    """
    Render an ``img`` tag as its alt text, e.g. ``[image: a giraffe]``.

    :param node: The tag.
    :param name: The tag's lower case name.
    :param base_url: The page's URL.
    :param list_depth: How deeply the tag is nested in lists.
    :returns: The alt text, or an empty string if the image has none.
    """
    alt = node.get("alt")
    return f"[image: {collapse_whitespace(alt).strip()}]" if isinstance(alt, str) and alt.strip() else ""


def _render_list(node: Tag, name: str, base_url: str, list_depth: int) -> str:
    """
    Render a ``ul`` or ``ol`` tag as a Markdown list, indented two spaces per level of nesting.

    :param node: The tag.
    :param name: The tag's lower case name: ``ol`` numbers its items, and ``ul`` marks them with ``-``.
    :param base_url: The page's URL, to make links absolute.
    :param list_depth: How deeply the tag is nested in lists.
    :returns: The list, or an empty string if it has no ``li`` items.
    """
    items = [child for child in node.children if isinstance(child, Tag) and child.name == "li"]
    lines = []
    for index, item in enumerate(items, start=1):
        marker = f"{index}." if name == "ol" else "-"
        text = "".join(render(child, base_url, list_depth + 1) for child in item.children).strip()
        text = re.sub(r"\n{2,}", "\n", text).replace("\n", "\n" + "  " * (list_depth + 1))
        lines.append(f"{'  ' * list_depth}{marker} {text}")
    return "\n\n" + "\n".join(lines) + "\n\n" if lines else ""


def _render_blockquote(node: Tag, name: str, base_url: str, list_depth: int) -> str:
    """
    Render a ``blockquote`` tag as a Markdown quote, each line starting with ``>``.

    :param node: The tag.
    :param name: The tag's lower case name.
    :param base_url: The page's URL, to make links absolute.
    :param list_depth: How deeply the tag is nested in lists.
    :returns: The quote, or an empty string if the tag has no text.
    """
    text = _render_children(node, base_url, list_depth).strip()
    return "\n\n" + "\n".join(f"> {line}" for line in text.splitlines()) + "\n\n" if text else ""


def _render_table(node: Tag, name: str, base_url: str, list_depth: int) -> str:
    """
    Render a ``table`` tag as a Markdown table, whose first row is its header.

    :param node: The tag.
    :param name: The tag's lower case name.
    :param base_url: The page's URL.
    :param list_depth: How deeply the tag is nested in lists.
    :returns: The table, or an empty string if no row has text.
    """
    rows = []
    for row in node.find_all("tr"):
        cells = [collapse_whitespace(cell.get_text(" ")).strip() for cell in row.find_all(["th", "td"])]
        if any(cells):
            rows.append("| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |")
    if not rows:
        return ""
    columns = rows[0].count(" | ") + 1
    rows.insert(1, "|" + " --- |" * columns)
    return "\n\n" + "\n".join(rows) + "\n\n"


def _render_block(node: Tag, name: str, base_url: str, list_depth: int) -> str:
    """
    Render a block tag, one of :data:`BLOCK_TAGS`, as a paragraph.

    :param node: The tag.
    :param name: The tag's lower case name.
    :param base_url: The page's URL, to make links absolute.
    :param list_depth: How deeply the tag is nested in lists.
    :returns: The paragraph, or an empty string if the tag has no text.
    """
    text = _render_children(node, base_url, list_depth).strip()
    return f"\n\n{text}\n\n" if text else ""


TagRenderer = Callable[[Tag, str, str, int], str]
"""A function that renders an HTML tag as Markdown, given the tag, its lower case name, the page's URL and its list depth."""


TAG_RENDERERS: dict[str, TagRenderer] = {
    "br": _render_line_break,
    "hr": _render_horizontal_rule,
    "pre": _render_preformatted,
    "code": _render_code,
    "strong": _render_bold,
    "b": _render_bold,
    "em": _render_italic,
    "i": _render_italic,
    "a": _render_link,
    "img": _render_image,
    "ul": _render_list,
    "ol": _render_list,
    "blockquote": _render_blockquote,
    "table": _render_table,
}
"""The function that renders each HTML tag, by its name, other than headings and :data:`BLOCK_TAGS`."""


def _tag_renderer(name: str) -> Optional[TagRenderer]:
    """
    Return the function that renders an HTML tag as Markdown.

    :param name: The tag's lower case name.
    :returns: The function, or None for a tag whose children are rendered as they are, e.g. ``span``.
    """
    if name in HEADINGS:
        return _render_heading
    if name in TAG_RENDERERS:
        return TAG_RENDERERS[name]
    if name in BLOCK_TAGS:
        return _render_block
    return None


def render(node, base_url: str, list_depth: int = 0) -> str:
    """
    Render an HTML node as Markdown.

    :param node: A BeautifulSoup node: a tag, a string, or a comment, which renders as nothing.
    :param base_url: The page's URL, to make links absolute. Links that are not http(s) become plain text.
    :param list_depth: How deeply the node is nested in lists, to indent list items.
    :returns: The Markdown.
    """
    if isinstance(node, Comment):
        return ""
    if isinstance(node, NavigableString):
        return collapse_whitespace(str(node))
    if not isinstance(node, Tag):
        return ""
    name = node.name.lower() if node.name else ""
    renderer = _tag_renderer(name)
    if renderer is None:
        return _render_children(node, base_url, list_depth)
    markdown = renderer(node, name, base_url, list_depth)
    return markdown


def html_to_markdown(html: bytes, base_url: str, encoding: Optional[str] = None) -> tuple[Optional[str], str]:
    """
    Convert an HTML page to Markdown.

    :param html: The HTML document.
    :param base_url: The URL of the page, to make links absolute.
    :param encoding: The character encoding declared by the server, if any.
    :returns: A tuple of the page title and its main content as Markdown.
    """
    soup = BeautifulSoup(html, "lxml", from_encoding=encoding)
    title = collapse_whitespace(soup.title.get_text()).strip() if soup.title else None
    base = soup.find("base", href=True)
    if isinstance(base, Tag) and isinstance(base.get("href"), str):
        base_url = urljoin(base_url, str(base["href"]))
    for tag in soup.find_all(REMOVED_TAGS):
        tag.decompose()
    for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
        comment.extract()
    root = soup.find("main") or soup.find("article")
    if not isinstance(root, Tag):
        root = soup.body if isinstance(soup.body, Tag) else soup
        for tag in root.find_all(BOILERPLATE_TAGS):
            tag.decompose()
    markdown = render(root, base_url)
    markdown = "\n".join(line.rstrip() for line in markdown.splitlines())
    markdown = re.sub(r"\n{3,}", "\n\n", markdown).strip()
    return title or None, markdown
