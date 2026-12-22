"""
Find the items of a Catalog, with their modifier groups in full, for the LLM.

The LLM knows nothing of a Catalog until it searches it, so :func:`find_items` is how it learns the ids, prices and
choices that it needs for :func:`~.lines.add_line`. A search matches items that contain every word of its
``query``, in any order and in any case, in their name, description, tags, category id or category name
(:func:`matches`), so "veggie pizza" finds a Margherita tagged ``vegetarian`` in the Pizzas category. An empty query
finds every item, and ``category`` narrows the search to one category.

Each item found comes with its modifier groups spelled out: their ``min`` and ``max``, their pricing, and their
options with prices and availability. That way the LLM can ask the customer "Medium or large?" without a second
call. Items that aren't available today are found too, marked ``available: false``, so that the LLM can tell the
customer that an item is sold out rather than claim that it doesn't exist.

A search returns at most :data:`~.const.MAX_FOUND_ITEMS` items, in the Catalog's order, and sets ``more`` when more
matched, so that the LLM knows to narrow its search.
"""

from smarter.apps.frontoffice.catalog.manifest.models.catalog.spec import (
    SAMCatalogSpec,
    SAMCatalogSpecItem,
)

from .availability import item_is_available
from .const import MAX_FOUND_ITEMS
from .lookups import groups_by_id
from .models import CartFoundItem, CartFoundItems, CartItemSearch


def matches(item: SAMCatalogSpecItem, words: list[str], category_names: dict[str, str]) -> bool:
    """
    Return whether an item matches every word of a search.

    :param item: The item.
    :param words: The search's words, in lowercase.
    :param category_names: The Catalog's category names, by their ids.
    :returns: True if each word is in the item's name, description, tags or category.
    """
    texts = [item.name, item.description or "", item.category or ""]
    texts.extend(item.tags)
    if item.category is not None:
        texts.append(category_names.get(item.category, ""))
    haystack = " ".join(texts).lower()
    for word in words:
        if word not in haystack:
            return False
    return True


def find_items(spec: SAMCatalogSpec, search: CartItemSearch) -> CartFoundItems:
    """
    Return the items of a Catalog that a search finds, with their modifier groups in full.

    Items that aren't available today are found too, so that the LLM can say so.

    :param spec: The Catalog's spec.
    :param search: The words to look for, and the category to look in.
    :returns: At most :data:`MAX_FOUND_ITEMS` items, in the Catalog's order.
    """
    category_names = {}
    for category in spec.categories:
        category_names[category.id] = category.name
    words = search.query.lower().split()
    groups = groups_by_id(spec)
    found = CartFoundItems(currency=spec.currency)
    for item in spec.items:
        if search.category and item.category != search.category:
            continue
        if not matches(item, words, category_names):
            continue
        if len(found.items) >= MAX_FOUND_ITEMS:
            found.more = True
            break
        item_groups = [groups[group_id] for group_id in item.modifierGroups]
        found_item = CartFoundItem(
            id=item.id,
            name=item.name,
            category=item.category,
            description=item.description,
            price=item.price,
            available=item_is_available(item),
            tags=item.tags,
            removable=item.removable,
            maxQuantity=item.maxQuantity,
            modifierGroups=item_groups,
        )
        found.items.append(found_item)
    return found


__all__ = [
    "find_items",
    "matches",
]
