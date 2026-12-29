"""
The Markdown helpers that the public tools share to show the lines of a file.

:func:`code_fence_language` chooses the language of a code block from the file's extension, and
:func:`numbered_excerpt` numbers the lines of a search hit. The search tools
(:mod:`smarter.apps.backoffice.mcpserver.protocol.tools.search`) and the reading tools
(:mod:`smarter.apps.backoffice.mcpserver.protocol.tools.reading`) use them.
"""

import posixpath

from smarter.apps.backoffice.mcpserver.services.search import SearchLine

CODE_FENCE_LANGUAGES = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".js": "javascript",
    ".jsx": "jsx",
    ".go": "go",
    ".json": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".sh": "bash",
    ".html": "html",
    ".css": "css",
    ".scss": "scss",
    ".tf": "hcl",
    ".hcl": "hcl",
    ".sql": "sql",
    ".rst": "rst",
    ".md": "markdown",
}
"""The language of a Markdown code fence, by file extension, so that a client highlights the code.

Others are ``text``.
"""


def code_fence_language(path: str) -> str:
    """
    Return the Markdown code fence language of a file.

    :param path: The file's path.
    :returns: The language, from :data:`CODE_FENCE_LANGUAGES`, or ``text``.
    """
    extension = posixpath.splitext(path)[1].lower()
    language = CODE_FENCE_LANGUAGES.get(extension, "text")
    return language


def numbered_excerpt(lines: list[SearchLine]) -> str:
    """
    Return a hit's lines, each after its line number, right-aligned, for a code block.

    :param lines: The hit's lines.
    :returns: The numbered lines, joined by newlines, e.g. ``10  text``. A shorter number is padded with spaces.
    """
    width = 1
    if lines:
        width = len(str(lines[-1].number))
    numbered = [f"{line.number:>{width}}  {line.text}" for line in lines]
    excerpt = "\n".join(numbered)
    return excerpt


__all__ = ["CODE_FENCE_LANGUAGES", "code_fence_language", "numbered_excerpt"]
