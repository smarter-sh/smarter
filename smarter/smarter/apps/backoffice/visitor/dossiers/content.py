"""
The first step of an analysis: taking an answer apart into the pieces that a dossier describes.

A vote is on one of the LLM's answers, as the chat rendered it: Markdown that can mix prose, images and Mermaid charts.
:func:`contents_of` splits it into three lists, because each kind is analyzed differently: the prose by a text model, an
image by a vision model, a chart by its first keyword alone. Images are only those that the chat would show, https urls
in Markdown's image syntax, each once even when the answer shows it twice. Charts are fenced code blocks whose language
is ``mermaid``. The text is what is left.

:func:`content_key` gives each piece the hash that identifies it in the LLMClient's dossiers, so that the same text,
image or chart, voted on in any session by anyone, finds the same dossier and is analyzed once. An image is identified by
its url, so the same picture at two urls is two pieces of content.

Nothing here reads the database or calls an LLM.
"""

import hashlib
import re
from dataclasses import dataclass, field

IMAGE_PATTERN = re.compile(r"!\[[^\]]*\]\((https://[^\s)]+)\)")
"""Markdown's image syntax, ``![description](https://...)``, whose url is group 1. The chat shows only https images."""

MERMAID_PATTERN = re.compile(r"```mermaid[^\n]*\n(.*?)```", re.DOTALL)
"""A fenced code block whose language is mermaid.

Group 1 is the diagram's source.
"""


@dataclass
class MessageContents:
    """
    The content of one of the LLM's answers: its text, and the images and charts in it.

    :ivar text: The answer's words, without its images and charts.
    :ivar images: The https urls of its images, in order, each once.
    :ivar charts: The sources of its Mermaid diagrams, in order.
    """

    text: str = ""
    images: list[str] = field(default_factory=list)
    charts: list[str] = field(default_factory=list)


def contents_of(text: str) -> MessageContents:
    """
    Split an answer's Markdown into its text, its images and its charts.

    :param text: The answer, as the chat renders it.
    :returns: The answer's contents.
    """
    images: list[str] = []
    for match in IMAGE_PATTERN.finditer(text):
        url = match.group(1)
        if url not in images:
            images.append(url)
    charts: list[str] = []
    for match in MERMAID_PATTERN.finditer(text):
        source = match.group(1).strip()
        if source:
            charts.append(source)
    without_images = IMAGE_PATTERN.sub("", text)
    without_charts = MERMAID_PATTERN.sub("", without_images)
    contents = MessageContents(text=without_charts.strip(), images=images, charts=charts)
    return contents


def content_key(kind: str, value: str) -> str:
    """
    Return the hash that stands for a piece of content in its LLMClient's dossiers.

    :param kind: A :class:`~smarter.apps.backoffice.visitor.models.ContentDossier.Kinds` value.
    :param value: An image's url, or a chart's or a text's own content.
    :returns: 64 hexadecimal digits.
    """
    digest = hashlib.sha256(f"{kind}:{value}".encode())
    return digest.hexdigest()


__all__ = [
    "IMAGE_PATTERN",
    "MERMAID_PATTERN",
    "content_key",
    "contents_of",
    "MessageContents",
]
