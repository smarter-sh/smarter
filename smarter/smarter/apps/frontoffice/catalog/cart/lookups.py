"""
A Catalog's spec, from its row, and the lookups of its items, modifier groups and options by id.

A :class:`~smarter.apps.frontoffice.catalog.models.Catalog` row keeps its manifest's lists as JSON, with prices as decimal
strings. :func:`spec_of` turns the row back into the manifest's model,
:class:`~smarter.apps.frontoffice.catalog.manifest.models.catalog.spec.SAMCatalogSpec`, which validates it again and makes
every price a :class:`~decimal.Decimal`. The rest of the package works only with that model, never with the row's
JSON, so that a price is never read as a string or a float by mistake. :func:`row_fields_of` is its inverse: the
row's fields of a spec, as the broker stores a manifest's and a source's load stores what it read.

An order line names everything by id: the item (``margherita``), each modifier group (``size``) and each option
(``large``). :func:`items_by_id` and :func:`groups_by_id` index the spec's lists by id, so that checking a line is a
dictionary lookup for each id, and :func:`option_named` finds an option in its group. :func:`option_list` lists a
group's available options for an error message, e.g. ``medium, large``, so that the LLM learns the valid ids from
the error itself and can correct its call without looking the item up again.
"""

from typing import Optional

from smarter.apps.frontoffice.catalog.manifest.models.catalog.spec import (
    SAMCatalogSpec,
    SAMCatalogSpecItem,
    SAMCatalogSpecModifierGroup,
    SAMCatalogSpecModifierOption,
)
from smarter.apps.frontoffice.catalog.models import Catalog
from smarter.common.exceptions import SmarterException
from smarter.lib.typing import SmarterDictType

from .availability import option_is_available


class CatalogNotLoadedError(SmarterException):
    """Raised when a Catalog has no contents yet, because it has never been loaded from its source."""

    @property
    def get_formatted_err_message(self):
        """The heading of the error in the api's response."""
        return "Smarter Catalog Not Loaded"


def row_fields_of(spec: SAMCatalogSpec) -> SmarterDictType:
    """
    Return the Catalog row's fields of a spec's contents: its currency, categories, modifier groups and items.

    The lists keep their manifest names, e.g. ``modifierGroups`` and ``maxQuantity``, and only the fields that the
    spec sets, so that the manifest is described as it was written, and prices are decimal strings, which keep them
    exact.

    :param spec: The spec.
    :returns: The fields, by the row's names: ``currency``, ``categories``, ``modifier_groups`` and ``items``.
    """
    categories = []
    for category in spec.categories:
        categories.append(category.model_dump(mode="json", exclude_unset=True))
    modifier_groups = []
    for group in spec.modifierGroups:
        modifier_groups.append(group.model_dump(mode="json", exclude_unset=True))
    items = []
    for item in spec.items:
        items.append(item.model_dump(mode="json", exclude_unset=True))
    retval: SmarterDictType = {
        "currency": spec.currency,
        "categories": categories,
        "modifier_groups": modifier_groups,
        "items": items,
    }
    return retval


def spec_of(catalog: Catalog) -> SAMCatalogSpec:
    """
    Return a Catalog's spec, as its manifest's model, from its row.

    :param catalog: The Catalog.
    :returns: The spec, whose prices are decimals.
    :raises CatalogNotLoadedError: If the Catalog's contents come from a source, which hasn't been loaded yet.
    """
    if not catalog.is_loaded:
        raise CatalogNotLoadedError(f"The menu of Catalog {catalog.name} hasn't been loaded from its source yet.")
    spec = SAMCatalogSpec(
        currency=catalog.currency,
        categories=catalog.categories,  # type: ignore[arg-type]
        modifierGroups=catalog.modifier_groups,  # type: ignore[arg-type]
        items=catalog.items,  # type: ignore[arg-type]
    )
    return spec


def items_by_id(spec: SAMCatalogSpec) -> dict[str, SAMCatalogSpecItem]:
    """
    Return a Catalog's items, by their ids.

    :param spec: The Catalog's spec.
    :returns: Each item, under its id.
    """
    items = {}
    for item in spec.items:
        items[item.id] = item
    return items


def groups_by_id(spec: SAMCatalogSpec) -> dict[str, SAMCatalogSpecModifierGroup]:
    """
    Return a Catalog's modifier groups, by their ids.

    :param spec: The Catalog's spec.
    :returns: Each group, under its id.
    """
    groups = {}
    for group in spec.modifierGroups:
        groups[group.id] = group
    return groups


def option_named(group: SAMCatalogSpecModifierGroup, option_id: str) -> Optional[SAMCatalogSpecModifierOption]:
    """
    Return one of a modifier group's options.

    :param group: The group.
    :param option_id: The option's id.
    :returns: The option, or None if the group has no such option.
    """
    for option in group.options:
        if option.id == option_id:
            return option
    return None


def option_list(group: SAMCatalogSpecModifierGroup) -> str:
    """
    Return the ids of a modifier group's available options, for an error message.

    :param group: The group.
    :returns: The ids, separated by commas.
    """
    ids = []
    for option in group.options:
        if option_is_available(option):
            ids.append(option.id)
    return ", ".join(ids)


__all__ = [
    "CatalogNotLoadedError",
    "groups_by_id",
    "items_by_id",
    "option_list",
    "option_named",
    "row_fields_of",
    "spec_of",
]
