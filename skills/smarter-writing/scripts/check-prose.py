#!/usr/bin/env python3
"""List the passages of a text that break the writing standard most often.

Reads Markdown, or a WordPress post's block markup (``.html``), and reports:

- ``anti-fact opening``: a paragraph whose first sentence opens with what is not true;
- ``anti-fact``: any other sentence that does;
- ``data``: a paragraph dense with numbers;
- ``choppy``: four or more short sentences in a row;
- ``fragment``: a paragraph of one sentence.

usage::

    skills/smarter-writing/scripts/check-prose.py <post.md>

Exits 1 when a paragraph opens with an anti-fact. The rest are for judgment.
"""

import argparse
import html
import re
import sys

NEGATIVE = r"(?:not|never|no|none|nothing|nobody|neither|nor|cannot|without|\w+n['’]t)"
OPENS_NEGATIVE = re.compile(rf"^(?:\W*[\w'’-]+\W+){{0,5}}?\W*{NEGATIVE}\b", re.IGNORECASE)
SUBORDINATE = re.compile(r"\b(?:who|that|which|when|where|because|until|if|so)\b", re.IGNORECASE)
OPENS_CONTRAST = re.compile(r"^(?:rather than|instead of|contrary to|far from|unlike)\b", re.IGNORECASE)
NUMBER = re.compile(r"(?<![\w.])[$€]?\d[\d,.]*%?")
SENTENCE_END = re.compile(r"(?<=[.!?])[\"”’)]*\s+(?=[\"“‘(]*[A-Z0-9`])")
SKIPPED = re.compile(r"^(#|\||>|!\[|[-*]\s|\d+\.\s|---)")

MAX_NUMBERS = 4
SHORT_SENTENCE_WORDS = 9
CHOPPY_RUN = 4


def markdown_paragraphs(text: str) -> list[tuple[int, str]]:
    """Return each prose paragraph of a Markdown text, with its first line's number."""
    paragraphs = []
    lines: list[str] = []
    start = 0
    in_code = False
    for number, line in enumerate(text.splitlines() + [""], 1):
        stripped = line.strip()
        is_fence = stripped.startswith("```")
        if is_fence:
            in_code = not in_code
        if stripped and not in_code and not is_fence:
            if not lines:
                start = number
            lines.append(stripped)
            continue
        if lines and not SKIPPED.match(lines[0]):
            paragraphs.append((start, " ".join(lines)))
        lines = []
    return paragraphs


def block_paragraphs(text: str) -> list[tuple[int, str]]:
    """Return each ``<p>`` of a WordPress post's block markup, with its line number."""
    paragraphs = []
    for match in re.finditer(r"<p\b[^>]*>(.*?)</p>", text, flags=re.DOTALL):
        prose = html.unescape(re.sub(r"<[^>]+>", "", match.group(1)))
        number = text.count("\n", 0, match.start()) + 1
        paragraphs.append((number, " ".join(prose.split())))
    return paragraphs


def is_anti_fact(sentence: str) -> bool:
    """Return whether a sentence opens with what is not true."""
    if OPENS_CONTRAST.match(sentence):
        return True
    match = OPENS_NEGATIVE.match(sentence)
    if not match:
        return False
    # "An attacker who can't ...": the negative is in a clause about the subject, not the claim.
    before_negative = " ".join(match.group(0).split()[:-1])
    return not SUBORDINATE.search(before_negative)


def has_choppy_run(sentences: list[str]) -> bool:
    """Return whether several short sentences follow each other."""
    run = 0
    for sentence in sentences:
        is_short = len(sentence.split()) <= SHORT_SENTENCE_WORDS
        run = run + 1 if is_short else 0
        if run >= CHOPPY_RUN:
            return True
    return False


def findings(paragraph: str) -> list[tuple[str, str]]:
    """Return the kind and the passage of each problem in one paragraph."""
    prose = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", paragraph).replace("**", "")
    sentences = [sentence for sentence in SENTENCE_END.split(prose) if sentence]
    found = []
    for index, sentence in enumerate(sentences):
        if is_anti_fact(sentence):
            kind = "anti-fact opening" if index == 0 else "anti-fact"
            found.append((kind, sentence))
    if len(NUMBER.findall(re.sub(r"`[^`]*`", "", prose))) >= MAX_NUMBERS:
        found.append(("data", prose))
    if has_choppy_run(sentences):
        found.append(("choppy", prose))
    if len(sentences) == 1:
        found.append(("fragment", prose))
    return found


def main() -> int:
    """Print the findings, and return 1 when a paragraph opens with an anti-fact."""
    parser = argparse.ArgumentParser(description="Check a text against the writing standard.")
    parser.add_argument("post", help="a Markdown file, or a post's block markup (.html)")
    args = parser.parse_args()

    with open(args.post, encoding="utf-8") as file:
        text = file.read()
    is_html = args.post.endswith((".html", ".htm"))
    paragraphs = block_paragraphs(text) if is_html else markdown_paragraphs(text)

    counts: dict[str, int] = {}
    for number, paragraph in paragraphs:
        for kind, passage in findings(paragraph):
            counts[kind] = counts.get(kind, 0) + 1
            print(f"{number:5d}  {kind:17s}  {passage[:140]}")
    summary = ", ".join(f"{count} {kind}" for kind, count in sorted(counts.items()))
    print(f"\n{len(paragraphs)} paragraphs: {summary or 'nothing to report'}")
    return 1 if counts.get("anti-fact opening") else 0


if __name__ == "__main__":
    sys.exit(main())
