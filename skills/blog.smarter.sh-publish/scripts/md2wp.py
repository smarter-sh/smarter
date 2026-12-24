#!/usr/bin/env python3
"""
Convert a blog.smarter.sh post from Markdown to WordPress block markup.

The published posts are stored as Gutenberg core blocks (heading, paragraph, list,
table, quote, separator) plus the SyntaxHighlighter plugin's code block, so a post
converted here edits in the block editor like the posts that were written there.
Only the Markdown that the release announcements use is supported: ATX headings,
paragraphs, ``-`` and ``1.`` lists (one level), pipe tables, ``>`` quotes, ``---``,
fenced code, ``![alt](url "caption")`` images and bare YouTube urls (as video
embeds) on a line of their own, and inline
bold, italics, code and links.

The post's ``# Title`` line and the date line after it are left out of the content,
because the theme prints the WordPress title and date above it. wp.py uses the
H1 as the post's title.

Usage: md2wp.py post.md > post.html
"""

import html
import json
import re
import sys

FENCE = re.compile(r"^```\s*([\w+-]*)\s*$")
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
BULLET = re.compile(r"^(\s*)(?:[-*]|(\d+)\.)\s+(.*)$")
IMAGE = re.compile(r'^!\[([^\]]*)\]\((\S+?)(?:\s+"([^"]*)")?\)\s*$')
YOUTUBE = re.compile(r"^(https://(?:youtu\.be/[\w-]+|(?:www\.)?youtube\.com/watch\?v=[\w-]+)\S*)\s*$")


def inline(text: str) -> str:
    """Render one line's inline Markdown as HTML, with code spans left verbatim."""
    spans: list[str] = []

    def stash(match: re.Match) -> str:
        spans.append(f"<code>{html.escape(match.group(1), quote=False)}</code>")
        return f"\x00{len(spans) - 1}\x00"

    text = html.escape(re.sub(r"`([^`]+)`", stash, text), quote=False)
    text = re.sub(
        r"\[([^\]]+)\]\(([^)\s]+)\)",
        lambda m: f'<a href="{html.escape(m.group(2))}">{m.group(1)}</a>',
        text,
    )
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: spans[int(m.group(1))], text)


def block(name: str, body: str, attrs: dict | None = None) -> str:
    """Wrap rendered HTML in a Gutenberg block comment."""
    opener = f"<!-- wp:{name} {json.dumps(attrs)} -->" if attrs else f"<!-- wp:{name} -->"
    return f"{opener}\n{body}\n<!-- /wp:{name} -->"


def paragraph(text: str) -> str:
    return block("paragraph", f"<p>{inline(text)}</p>")


def table(rows: list[str]) -> str:
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
    head, body = cells[0], [r for r in cells[1:] if not all(re.fullmatch(r":?-+:?", c) for c in r)]
    thead = "".join(f"<th>{inline(c)}</th>" for c in head)
    tbody = "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in body)
    # Automatic layout, so each column is as wide as its content. The fixed layout gave a column
    # of step numbers as much width as a column of sentences.
    figure = (
        '<figure class="wp-block-table"><table>'
        f"<thead><tr>{thead}</tr></thead><tbody>{tbody}</tbody></table></figure>"
    )
    return block("table", figure, {"hasFixedLayout": False})


def image(alt: str, url: str, caption: str | None) -> str:
    """An image block, linked to the full-size file, with an optional caption."""
    src = html.escape(url)
    figcaption = f'<figcaption class="wp-element-caption">{inline(caption)}</figcaption>' if caption else ""
    figure = (
        f'<figure class="wp-block-image"><a href="{src}"><img src="{src}" alt="{html.escape(alt)}"/></a>'
        f"{figcaption}</figure>"
    )
    return block("image", figure, {"linkDestination": "media"})


def youtube(url: str) -> str:
    """A YouTube embed block, which WordPress renders through oEmbed as the video player."""
    figure = (
        '<figure class="wp-block-embed is-type-video is-provider-youtube wp-block-embed-youtube '
        'wp-embed-aspect-16-9 wp-has-aspect-ratio"><div class="wp-block-embed__wrapper">\n'
        f"{url}\n</div></figure>"
    )
    attrs = {
        "url": url,
        "type": "video",
        "providerNameSlug": "youtube",
        "responsive": True,
        "className": "wp-embed-aspect-16-9 wp-has-aspect-ratio",
    }
    return block("embed", figure, attrs)


def media_block(line: str) -> str | None:
    """An image or YouTube embed block for a line that holds only an image or a video url, else None."""
    video = YOUTUBE.match(line)
    if video:
        return youtube(video.group(1))
    picture = IMAGE.match(line)
    return image(*picture.groups()) if picture else None


def bullets(items: list[str], ordered: bool) -> str:
    tag = "ol" if ordered else "ul"
    lis = "\n\n".join(block("list-item", f"<li>{inline(i)}</li>") for i in items)
    return block("list", f'<{tag} class="wp-block-list">{lis}</{tag}>', {"ordered": True} if ordered else None)


DATE_LINE = re.compile(r"^(?:[A-Z][a-z]+ )(?:\d{1,2}, )?\d{4}(?P<rest>.*)· The Smarter Project\s*$")


def split_header(markdown: str) -> tuple[str | None, str]:
    """
    Take the post's ``# Title`` line, and the date line after it, off the top.

    The theme prints the WordPress title and the publication date above every post,
    so leaving them in the content shows each one twice. A date line that says
    ``October 21, 2026, updated October 25 for v0.36.20 · The Smarter Project``
    keeps its update note, as an italic first paragraph.

    Returns the H1's text as plain text (or None when the post has no H1), and the rest.
    """
    lines = markdown.splitlines()
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i == len(lines) or not lines[i].startswith("# "):
        return None, markdown
    title = re.sub(r"[`*]", "", lines[i][2:]).strip()
    i += 1
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines) and (date := DATE_LINE.match(lines[i].strip())):
        i += 1
        note = re.match(r",\s*(updated .*?)\s*$", date.group("rest"))
        if note:
            lines.insert(i, f"*{note.group(1)[0].upper()}{note.group(1)[1:]}.*")
    return title, "\n".join(lines[i:])


# SyntaxHighlighter's brush names, by a code fence's language. An unknown one renders as plain, curly-quoted text.
BRUSHES = {
    "console": "bash",
    "sh": "bash",
    "shell": "bash",
    "zsh": "bash",
    "js": "jscript",
    "javascript": "jscript",
    "ts": "jscript",
    "typescript": "jscript",
    "json": "jscript",
    "toml": "plain",
    "ini": "plain",
    "text": "plain",
    "": "plain",
}


def code_block(lines: list[str], i: int, fence_language: str) -> tuple[str, int]:
    """
    Convert a fenced code block, from its opening fence, to a SyntaxHighlighter block.

    :param lines: The post's lines.
    :param i: The index of the opening fence.
    :param fence_language: The language that the fence names, e.g. console, or an empty string.
    :returns: The block, and the index of the line after the closing fence.
    """
    code = []
    i += 1
    while i < len(lines) and not FENCE.match(lines[i]):
        code.append(lines[i])
        i += 1
    i += 1
    language = BRUSHES.get(fence_language, fence_language)
    pre = f'<pre class="wp-block-syntaxhighlighter-code">{html.escape(chr(10).join(code), quote=False)}</pre>'
    attributes = {"language": language} if language else None
    return block("syntaxhighlighter/code", pre, attributes), i


def heading_block(heading: re.Match) -> str:
    """
    Convert a Markdown heading to a heading block.

    :param heading: The heading line's match of HEADING.
    :returns: The block. Level 2, the block's default, has no level attribute.
    """
    level = len(heading.group(1))
    body = f'<h{level} class="wp-block-heading">{inline(heading.group(2).strip())}</h{level}>'
    attributes = {"level": level} if level != 2 else None
    return block("heading", body, attributes)


def table_block(lines: list[str], i: int) -> tuple[str, int]:
    """
    Convert the table that starts at a line to a table block.

    :param lines: The post's lines.
    :param i: The index of the table's first row.
    :returns: The block, and the index of the line after the table.
    """
    rows = []
    while i < len(lines) and lines[i].lstrip().startswith("|"):
        rows.append(lines[i])
        i += 1
    return table(rows), i


def quote_block(lines: list[str], i: int) -> tuple[str, int]:
    """
    Convert the block quote that starts at a line, its paragraphs separated by blank quoted lines, to a quote block.

    :param lines: The post's lines.
    :param i: The index of the quote's first line.
    :returns: The block, and the index of the line after the quote.
    """
    quoted = []
    while i < len(lines) and lines[i].startswith(">"):
        quoted.append(lines[i][1:].strip())
        i += 1
    paras = [p.strip() for p in "\n".join(quoted).split("\n\n")]
    inner = "\n\n".join(paragraph(" ".join(p.split())) for p in paras if p)
    return block("quote", f'<blockquote class="wp-block-quote">{inner}</blockquote>'), i


def list_block(lines: list[str], i: int, ordered: bool) -> tuple[str, int]:
    """
    Convert the list that starts at a line to a list block.

    An indented line continues the item above it.

    :param lines: The post's lines.
    :param i: The index of the list's first item.
    :param ordered: True for a numbered list.
    :returns: The block, and the index of the line after the list.
    """
    items: list[str] = []
    while i < len(lines):
        item = BULLET.match(lines[i])
        if item:
            items.append(item.group(3).strip())
        elif lines[i].startswith(("  ", "\t")) and lines[i].strip() and items:
            items[-1] += " " + lines[i].strip()
        else:
            break
        i += 1
    return bullets(items, ordered), i


def starts_another_block(line: str) -> bool:
    """
    Return True if a line starts a block other than a paragraph: a fence, an image, a heading, a list, a table or a quote.

    :param line: The line.
    :returns: Whether a paragraph ends before it.
    """
    if FENCE.match(line) or IMAGE.match(line) or HEADING.match(line) or BULLET.match(line):
        return True
    return line.lstrip().startswith(("|", ">"))


def paragraph_block(lines: list[str], i: int) -> tuple[str, int]:
    """
    Convert the paragraph that starts at a line, up to a blank line or the start of another block.

    :param lines: The post's lines.
    :param i: The index of the paragraph's first line.
    :returns: The block, and the index of the line after the paragraph.
    """
    text = [lines[i].strip()]
    i += 1
    while i < len(lines) and lines[i].strip() and not starts_another_block(lines[i]):
        text.append(lines[i].strip())
        i += 1
    return paragraph(" ".join(text)), i


def next_block(lines: list[str], i: int) -> tuple[str, int]:
    """
    Convert the block that starts at a line that isn't blank.

    :param lines: The post's lines.
    :param i: The index of the block's first line.
    :returns: The block, and the index of the line after it.
    """
    line = lines[i]
    fence = FENCE.match(line)
    if fence:
        return code_block(lines, i, fence.group(1))
    media = media_block(line)
    if media:
        return media, i + 1
    heading = HEADING.match(line)
    if heading:
        return heading_block(heading), i + 1
    if re.fullmatch(r"\s*(-{3,}|\*{3,})\s*", line):
        return block("separator", '<hr class="wp-block-separator has-alpha-channel-opacity"/>'), i + 1
    if line.lstrip().startswith("|"):
        return table_block(lines, i)
    if line.startswith(">"):
        return quote_block(lines, i)
    item = BULLET.match(line)
    if item:
        ordered = item.group(2) is not None
        return list_block(lines, i, ordered)
    return paragraph_block(lines, i)


def convert(markdown: str) -> str:
    """Convert a post to block markup, without its H1 and date line (see split_header)."""
    lines = split_header(markdown)[1].splitlines()
    blocks: list[str] = []
    i = 0
    while i < len(lines):
        if not lines[i].strip():
            i += 1
            continue
        converted, i = next_block(lines, i)
        blocks.append(converted)
    return "\n\n".join(blocks) + "\n"


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as f:
        sys.stdout.write(convert(f.read()))
