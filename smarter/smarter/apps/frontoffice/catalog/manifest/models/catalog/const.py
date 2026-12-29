"""The defaults and limits of a Catalog manifest, and the pattern of the ids in it."""

from smarter_types import SAMKinds

MANIFEST_KIND = SAMKinds.CATALOG.value
"""The ``kind`` of the manifest."""

DEFAULT_CURRENCY = "USD"
"""The currency of a Catalog's prices, unless its manifest says otherwise."""

# the dash and underscore come first in the second character class: written after a-z0-9, Sphinx would read
# "a-z0-9_" in the field's documented pattern as a link to a target named a-z0-9.
ID_PATTERN = r"^[a-z0-9][-_a-z0-9]{0,49}$"
"""An id in a Catalog: 1 to 50 lowercase letters, digits, underscores and dashes, starting with a letter or a digit."""

MAX_NAME_LENGTH = 100
"""The longest name of a category, an item, a modifier group or one of its options."""

MAX_DESCRIPTION_LENGTH = 1000
"""The longest description of a category, an item or a modifier group."""

MAX_CATEGORIES = 100
"""The most categories in a Catalog."""

MAX_MODIFIER_GROUPS = 200
"""The most modifier groups in a Catalog."""

MAX_OPTIONS = 50
"""The most options in a modifier group."""

MAX_ITEMS = 1000
"""The most items in a Catalog."""

MAX_TAGS = 20
"""The most tags of an item."""

MAX_REMOVABLE = 30
"""The most ingredients that a customer may remove from an item."""

DEFAULT_MAX_QUANTITY = 20
"""The most of one item, with the same choices, that one line of an order may have."""

MAX_QUANTITY = 99
"""The highest maxQuantity that an item may have."""

MAX_PRICE_DIGITS = 10
"""The most digits of a price, before and after its decimal point together."""

MAX_PRICE_DECIMALS = 4
"""The most digits of a price after its decimal point."""

DEFAULT_REFRESH_MINUTES = 60
"""How often a Catalog with a source is loaded again, unless its manifest says otherwise."""

MIN_REFRESH_MINUTES = 5
"""The shortest interval at which a Catalog may be loaded again from its source."""

MAX_REFRESH_MINUTES = 7 * 24 * 60
"""The longest interval at which a Catalog may be loaded again from its source: a week."""

MAX_SOURCE_BYTES = 5_000_000
"""The largest Catalog, in bytes, that a source may return."""
