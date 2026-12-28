"""
The limits of a cart, and the zero that its totals start from.

A cart is filled by an LLM, one tool call at a time, so nothing but these limits stops a confused or manipulated
LLM from adding a thousand lines, or writing an essay into a line's note. Each limit is checked where the value
enters the cart: :data:`MAX_NOTE_LENGTH` by the request models in
:mod:`~smarter.apps.frontoffice.catalog.cart.models`, which refuse a longer note before any code runs;
:data:`MAX_LINES` by :func:`~.lines.add_line`, which refuses the line that would exceed it; and
:data:`MAX_FOUND_ITEMS` by :func:`~.search.find_items`, which stops there and says that more items matched, so that
one search of a large Catalog doesn't fill the LLM's context window.

:data:`ZERO` is the decimal that every total starts from. It is ``Decimal("0")``, built from a string, as every
amount in this package is: a binary fraction such as ``0.1`` can't hold a price exactly, and a total built from one
would be off by a fraction of a cent.
"""

from decimal import Decimal

MAX_NOTE_LENGTH = 200
"""The longest note on a line of a cart, e.g. "well done"."""


MAX_LINES = 50
"""The most lines in one cart."""


MAX_FOUND_ITEMS = 50
"""The most items that one search of a Catalog returns."""


ZERO = Decimal("0")
"""The decimal that every total starts from."""


__all__ = [
    "MAX_FOUND_ITEMS",
    "MAX_LINES",
    "MAX_NOTE_LENGTH",
    "ZERO",
]
