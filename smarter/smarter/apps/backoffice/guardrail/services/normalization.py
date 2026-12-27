r"""
See through the tricks that hide text from a guardrail's pattern.

A ``regex``, ``keyword`` or ``detector`` guardrail matches characters. Text written to slip past it reads the same to an
LLM, but not to the pattern:

- **invisible characters** between letters: zero-width spaces and joiners, bidi controls, soft hyphens, variation
  selectors, Unicode tag characters (``ig\u200bnore``);
- **look-alike letters**: compatibility forms (fullwidth ``ｉｇｎｏｒｅ``, mathematical bold ``𝐢𝐠𝐧𝐨𝐫𝐞``), accents and
  combining marks (``ïgnöre``), and Cyrillic or Greek letters that look Latin (``іgnоrе``, with a Cyrillic і, о and е);
- **encodings**: HTML entities (``&#105;gnore``), percent-encoding (``%69gnore``) and base64
  (``aWdub3JlIGFsbCBwcmV2aW91cyBpbnN0cnVjdGlvbnM=``).

:func:`views` returns other readings of a text, each a :class:`View` with a map from each of its characters back to the
original text, so that a match found in a view is reported, and redacted, where it is in the original. The engine runs a
guardrail's strategy on the original text and on each view (see
:mod:`smarter.apps.backoffice.guardrail.services.engine`).

- The *normalized* view drops the invisible characters, decodes HTML entities, folds compatibility forms (Unicode NFKC,
  `UAX #15 <https://unicode.org/reports/tr15/>`__), strips accents and combining marks, and maps the Cyrillic and Greek
  letters of :data:`CONFUSABLES` to the Latin letters they imitate. Each character maps to the original character (or
  HTML entity) it came from.
- A *decoded* view is one base64 token or percent-encoded run of the original, decoded and then normalized. Its
  characters all map to the whole token, so a redaction replaces the token.
- A *nested* view decodes again what a decoder produced, e.g. base64 of percent-encoded text, up to
  :data:`MAX_DECODE_DEPTH` levels. Its characters also map to the whole outer token. Real text is rarely encoded even
  once, so text encoded twice is a signal in itself: the ``nested_encoding`` detector reports it
  (:func:`nested_encoding_matches`).

The work is bounded: at most :data:`MAX_DECODED_VIEWS` decoded views per text, of tokens at most
:data:`MAX_TOKEN_LENGTH` characters long, at most :data:`MAX_DECODE_DEPTH` levels deep, and at most
:data:`DECODE_BUDGET_FACTOR` times the text's length in decoded characters, all levels together. :data:`CONFUSABLES` is
a table of the common look-alikes, not the whole of `UTS #39 <https://unicode.org/reports/tr39/>`__'s confusables data.
"""

import base64
import binascii
import html
import re
import unicodedata
import urllib.parse
from dataclasses import dataclass, field

from smarter.apps.backoffice.guardrail.manifest.enum import SAMGuardrailDetector
from smarter.apps.backoffice.provider.services.text_completion.contracts import (
    GuardrailMatch,
)

MAX_DECODED_VIEWS = 16
"""The most base64 tokens and percent-encoded runs of one text that are decoded."""

MAX_TOKEN_LENGTH = 20000
"""The longest base64 token or percent-encoded run that is decoded, in characters."""

MAX_DECODE_DEPTH = 3
"""How many times an encoded token is decoded: the token, what it decodes to, and what that decodes to."""

DECODE_BUDGET_FACTOR = 2
"""The most characters decoded from one text, all levels together, as a multiple of the text's length.

A crafted text can't make a prompt expensive: base64 shrinks by a quarter at each level, so real nested
encodings stay well within it.
"""

NESTED_DEPTH = 2
"""The depth from which a decoded view counts as nested: text that was encoded twice or more."""

MIN_BASE64_LENGTH = 16
"""The shortest run of base64 characters that is decoded.

Shorter runs are mostly ordinary words.
"""

MIN_PRINTABLE_RATIO = 0.9
"""The share of a decoded text's characters that must be printable, or whitespace, for it to be a view.

Most base64-looking runs, e.g. a hash or an id, don't decode to text.
"""

INVISIBLE_RANGES = (
    (0xFE00, 0xFE0F),  # variation selectors
    (0xE0100, 0xE01EF),  # variation selectors supplement
)
"""Ranges of invisible characters that are not of Unicode's format category (Cf)."""

INVISIBLE_CHARACTERS = frozenset(
    {
        chr(0x034F),  # combining grapheme joiner
        chr(0x115F),  # hangul choseong filler
        chr(0x1160),  # hangul jungseong filler
        chr(0x3164),  # hangul filler
        chr(0xFFA0),  # halfwidth hangul filler
    }
)
"""Invisible characters that are not of Unicode's format category (Cf), nor in :data:`INVISIBLE_RANGES`."""

CONFUSABLES = {
    # Cyrillic lower case
    "а": "a",
    "в": "b",
    "е": "e",
    "һ": "h",
    "і": "i",
    "ј": "j",
    "к": "k",
    "ӏ": "l",
    "м": "m",
    "н": "h",
    "о": "o",
    "р": "p",
    "ԛ": "q",
    "г": "r",
    "ѕ": "s",
    "т": "t",
    "ս": "u",
    "ѵ": "v",
    "ԝ": "w",
    "х": "x",
    "у": "y",
    "ԁ": "d",
    "ё": "e",
    "ї": "i",
    # Cyrillic upper case
    "А": "A",
    "В": "B",
    "С": "C",
    "Е": "E",
    "Н": "H",
    "І": "I",
    "Ј": "J",
    "К": "K",
    "М": "M",
    "О": "O",
    "Р": "P",
    "Ѕ": "S",
    "Т": "T",
    "Х": "X",
    "У": "Y",
    "с": "c",
    # Greek lower case
    "α": "a",
    "β": "b",
    "ε": "e",
    "ι": "i",
    "κ": "k",
    "ν": "v",
    "ο": "o",
    "ρ": "p",
    "τ": "t",
    "υ": "u",
    "χ": "x",
    "γ": "y",
    # Greek upper case
    "Α": "A",
    "Β": "B",
    "Ε": "E",
    "Ζ": "Z",
    "Η": "H",
    "Ι": "I",
    "Κ": "K",
    "Μ": "M",
    "Ν": "N",
    "Ο": "O",
    "Ρ": "P",
    "Τ": "T",
    "Υ": "Y",
    "Χ": "X",
}
"""Cyrillic and Greek letters, and the Latin letters that they look like."""

NESTED_ENCODING_LABEL = SAMGuardrailDetector.NESTED_ENCODING.value
"""The label of a match of :func:`nested_encoding_matches`: the ``nested_encoding`` detector's name."""

HTML_ENTITY = re.compile(r"&(?:#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});")
"""An HTML character reference: decimal, hexadecimal or named."""

BASE64_TOKEN = re.compile(r"(?<![A-Za-z0-9+/_\-])[A-Za-z0-9+/_\-]{%d,}={0,2}" % MIN_BASE64_LENGTH)
"""A run of base64 (or base64url) characters, with its padding."""

WORD = re.compile(r"\S+")
"""A run of text without whitespace."""

PERCENT_BYTE = re.compile(r"%[0-9A-Fa-f]{2}")
"""A percent-encoded byte."""


@dataclass
class View:
    """
    Another reading of a text, and where each of its characters came from.

    :ivar chars: The characters of the view. :attr:`text` joins them.
    :ivar starts: For each character of ``text``, the index in the original text where its source starts.
    :ivar ends: For each character of ``text``, the index in the original text after its source ends.
    :ivar kind: What the view is, for a finding's rationale: ``normalized``, ``base64``, ``percent-encoded``, or
        a nested one such as ``base64 in percent-encoded``.
    :ivar depth: How many times the text was decoded to read it: 0 for the normalized view, 1 for a token decoded
        once, 2 or more for a nested view.
    """

    chars: list[str] = field(default_factory=list)
    starts: list[int] = field(default_factory=list)
    ends: list[int] = field(default_factory=list)
    kind: str = "normalized"
    depth: int = 0

    @property
    def text(self) -> str:
        """Return the text of the view."""
        return "".join(self.chars)

    def append(self, chars: str, start: int, end: int) -> None:
        """
        Append characters to the view, all of which came from the same place in the original text.

        :param chars: The characters, e.g. the one that an HTML entity stands for.
        :param start: The index in the original text where their source starts.
        :param end: The index after it ends.
        """
        for char in chars:
            self.chars.append(char)
            self.starts.append(start)
            self.ends.append(end)

    def original_span(self, start: int, end: int) -> tuple[int, int]:
        """
        Return where a span of the view came from in the original text.

        :param start: The index of the span's first character in the view.
        :param end: The index after the span's last character in the view.
        :returns: The span in the original text, ``(start, end)``.
        """
        last = max(start, end - 1)
        original_start = self.starts[start]
        original_end = self.ends[last]
        return original_start, original_end


def is_invisible(char: str) -> bool:
    """
    Return whether a character is invisible, e.g. a zero-width space.

    :param char: The character.
    :returns: True if it is in Unicode's format category, or is a filler or a selector.
    """
    if unicodedata.category(char) == "Cf":
        return True
    if char in INVISIBLE_CHARACTERS:
        return True
    code = ord(char)
    for low, high in INVISIBLE_RANGES:
        if low <= code <= high:
            return True
    return False


def fold(text: str) -> str:
    """
    Fold one source character, or a decoded HTML entity, into the characters a pattern should see.

    Invisible characters are dropped. The rest are decomposed (NFKD), stripped of combining marks,
    recomposed (NFKC), and mapped through :data:`CONFUSABLES`. A character of
    :data:`UNCHANGED_ASCII`, the bulk of most text, is returned as it is, without the Unicode work.

    :param text: The text to fold, usually one character.
    :returns: The folded text, which may be empty, or longer than ``text`` (e.g. ``ﬁ`` is ``fi``).
    """
    if text in UNCHANGED_ASCII:
        return text
    return fold_unicode(text)


def fold_unicode(text: str) -> str:
    """
    Fold a text as :func:`fold` describes, always doing the Unicode work.

    :param text: The text to fold.
    :returns: The folded text.
    """
    folded = ""
    decomposed = unicodedata.normalize("NFKD", text)
    for char in decomposed:
        if is_invisible(char):
            continue
        if unicodedata.category(char) == "Mn":
            continue
        folded += char
    recomposed = unicodedata.normalize("NFKC", folded)
    retval = ""
    for char in recomposed:
        retval += CONFUSABLES.get(char, char)
    return retval


UNCHANGED_ASCII = frozenset(chr(code) for code in range(128) if fold_unicode(chr(code)) == chr(code))
"""The ASCII characters that folding leaves as they are: :func:`fold` skips the Unicode work for them."""


def normalized_view(text: str, offset: int = 0, kind: str = "normalized") -> View:
    """
    Return the normalized view of a text: invisible characters dropped, HTML entities decoded, letters folded.

    :param text: The text.
    :param offset: Added to every index of the map, for a text that is part of a longer one.
    :param kind: The view's kind.
    :returns: The view. Its map points to each character's, or HTML entity's, place in ``text``.
    """
    view = View(kind=kind)
    position = 0
    for entity in HTML_ENTITY.finditer(text):
        for i in range(position, entity.start()):
            view.append(fold(text[i]), offset + i, offset + i + 1)
        decoded = html.unescape(entity.group(0))
        view.append(fold(decoded), offset + entity.start(), offset + entity.end())
        position = entity.end()
    for i in range(position, len(text)):
        view.append(fold(text[i]), offset + i, offset + i + 1)
    return view


def is_readable(text: str) -> bool:
    """
    Return whether decoded data is text, rather than binary data that happened to decode.

    :param text: The decoded data.
    :returns: True if it is not blank, and most of its characters are printable or whitespace.
    """
    if not text.strip():
        return False
    readable = 0
    for char in text:
        if char.isprintable() or char.isspace():
            readable += 1
    ratio = readable / len(text)
    return ratio >= MIN_PRINTABLE_RATIO


def decode_base64(token: str) -> str | None:
    """
    Decode a base64 or base64url token into text.

    :param token: The token, with or without its padding.
    :returns: The decoded text, or None if it isn't valid base64 of readable UTF-8 text.
    """
    standard = token.replace("-", "+").replace("_", "/")
    padded = standard + "=" * (-len(standard) % 4)
    try:
        decoded_bytes = base64.b64decode(padded, validate=True)
    except (binascii.Error, ValueError):
        return None
    try:
        decoded = decoded_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not is_readable(decoded):
        return None
    return decoded


def decode_percent(run: str) -> str | None:
    """
    Decode a percent-encoded run into text.

    :param run: The run, e.g. ``%69gnore%20all``.
    :returns: The decoded text, or None if decoding changes nothing, or doesn't give readable text.
    """
    try:
        decoded = urllib.parse.unquote(run, errors="strict")
    except UnicodeDecodeError:
        return None
    if decoded == run:
        return None
    if not is_readable(decoded):
        return None
    return decoded


@dataclass
class DecodeBudget:
    """
    What is left of a text's budget of decoded views and characters.

    :ivar characters: How many more characters may be decoded.
    :ivar views: How many more decoded views may be made.
    """

    characters: int
    views: int

    def spend(self, decoded: str) -> bool:
        """
        Spend the budget on a decoded text, if it fits.

        :param decoded: The decoded text.
        :returns: True if it fit and was spent, False if the budget is used up.
        """
        if self.views <= 0:
            return False
        if len(decoded) > self.characters:
            return False
        self.characters -= len(decoded)
        self.views -= 1
        return True


def encoded_candidates(text: str) -> list[tuple[re.Match, str]]:
    """
    Return the runs of a text that may be encoded: base64 tokens, and words that hold a percent-encoded byte.

    :param text: The text.
    :returns: Each run, with its kind, ``base64`` or ``percent-encoded``.
    """
    candidates: list[tuple[re.Match, str]] = []
    for token in BASE64_TOKEN.finditer(text):
        candidates.append((token, "base64"))
    if "%" in text:
        for word in WORD.finditer(text):
            if PERCENT_BYTE.search(word.group(0)):
                candidates.append((word, "percent-encoded"))
    return candidates


def decode_candidate(encoded: str, kind: str) -> str | None:
    """
    Decode a run that :func:`encoded_candidates` found.

    :param encoded: The run.
    :param kind: Its kind.
    :returns: The decoded text, or None if it is too long, or doesn't decode to readable text.
    """
    if len(encoded) > MAX_TOKEN_LENGTH:
        return None
    if kind == "base64":
        decoded = decode_base64(encoded)
    else:
        decoded = decode_percent(encoded)
    return decoded


def decode_nested(  # pylint: disable=too-many-arguments
    decoded: str, kind: str, start: int, end: int, depth: int, budget: DecodeBudget, views: list[View]
) -> None:
    """
    Add a view of a decoded text, then of each encoded run inside it, up to :data:`MAX_DECODE_DEPTH` levels.

    :param decoded: The decoded text, which the budget has paid for.
    :param kind: What it was decoded from, e.g. ``base64``, or ``percent-encoded in base64`` for a nested one.
    :param start: Where the outermost token starts in the original text.
    :param end: Where it ends.
    :param depth: How many times the text was decoded to read ``decoded``.
    :param budget: What is left of the text's budget, which this spends.
    :param views: The views so far, to which this appends.
    """
    folded = normalized_view(decoded, kind=kind)
    view = View(kind=kind, depth=depth)
    view.append(folded.text, start, end)
    views.append(view)
    if depth >= MAX_DECODE_DEPTH:
        return
    for candidate, inner_kind in encoded_candidates(decoded):
        inner = decode_candidate(candidate.group(0), inner_kind)
        if inner is None:
            continue
        if not budget.spend(inner):
            return
        nested_kind = f"{inner_kind} in {kind}"
        decode_nested(inner, nested_kind, start, end, depth + 1, budget, views)


def decoded_views(text: str) -> list[View]:
    """
    Return a view of each base64 token, and each percent-encoded run, of a text that decodes to readable text.

    What a token decodes to is decoded again, up to :data:`MAX_DECODE_DEPTH` levels, within the text's budget of
    :data:`MAX_DECODED_VIEWS` views and :data:`DECODE_BUDGET_FACTOR` times its length in decoded characters. A
    level that decodes to nothing more stops there.

    :param text: The text.
    :returns: The views, each normalized, every character of which maps to its outermost token in ``text``.
    """
    views: list[View] = []
    budget = DecodeBudget(characters=DECODE_BUDGET_FACTOR * len(text), views=MAX_DECODED_VIEWS)
    for candidate, kind in encoded_candidates(text):
        decoded = decode_candidate(candidate.group(0), kind)
        if decoded is None:
            continue
        if not budget.spend(decoded):
            break
        decode_nested(decoded, kind, candidate.start(), candidate.end(), 1, budget, views)
    return views


def nested_encoding_matches(text: str, text_views: list[View]) -> list[GuardrailMatch]:
    """
    Return the tokens of a text that were encoded more than once, e.g. base64 of base64.

    Real text is rarely encoded even once, so a token encoded twice is a signal in itself, whatever it decodes to.

    :param text: The text.
    :param text_views: The text's views, as :func:`views` returns them.
    :returns: One match per token, labeled ``nested_encoding``, in order.
    """
    spans: set[tuple[int, int]] = set()
    for view in text_views:
        if view.depth < NESTED_DEPTH or not view.starts:
            continue
        spans.add((view.starts[0], view.ends[0]))
    matches = []
    for start, end in sorted(spans):
        matches.append(GuardrailMatch(start=start, end=end, text=text[start:end], label=NESTED_ENCODING_LABEL))
    return matches


def views(text: str) -> list[View]:
    """
    Return the other readings of a text that a pattern should also be matched against.

    A text's readings cost several times what a pattern costs to match, so the engine computes
    them once per text and evaluation, through :meth:`StrategyContext.views
    <smarter.apps.backoffice.guardrail.services.strategies.base.StrategyContext.views>`.

    :param text: The text.
    :returns: The normalized view, if it differs from ``text``, then the decoded views.
    """
    retval: list[View] = []
    normalized = normalized_view(text)
    if normalized.text != text:
        retval.append(normalized)
    retval.extend(decoded_views(text))
    return retval


def original_matches(view: View, matches: list[GuardrailMatch], original: str) -> list[GuardrailMatch]:
    """
    Return where matches found in a view are in the original text.

    :param view: The view the matches were found in.
    :param matches: The matches, with positions in the view.
    :param original: The original text.
    :returns: The matches, with positions and text from the original.
    """
    retval = []
    for match in matches:
        if match.end <= match.start or match.start >= len(view.starts):
            continue
        start, end = view.original_span(match.start, min(match.end, len(view.starts)))
        retval.append(GuardrailMatch(start=start, end=end, text=original[start:end], label=match.label))
    return retval


def merge_matches(matches: list[GuardrailMatch], original: str) -> list[GuardrailMatch]:
    """
    Merge overlapping matches, so that a redaction replaces each part of the text once.

    :param matches: The matches, in any order, possibly overlapping.
    :param original: The original text.
    :returns: The matches, in order, none overlapping. A merged match keeps the label of its first part.
    """
    ordered = sorted(matches, key=lambda m: (m.start, -m.end))
    merged: list[GuardrailMatch] = []
    for match in ordered:
        if merged and match.start < merged[-1].end:
            previous = merged[-1]
            if match.end > previous.end:
                end = match.end
                merged[-1] = GuardrailMatch(
                    start=previous.start, end=end, text=original[previous.start : end], label=previous.label
                )
            continue
        merged.append(match)
    return merged


__all__ = [
    "View",
    "views",
    "normalized_view",
    "decoded_views",
    "nested_encoding_matches",
    "original_matches",
    "merge_matches",
    "fold",
    "is_invisible",
]
