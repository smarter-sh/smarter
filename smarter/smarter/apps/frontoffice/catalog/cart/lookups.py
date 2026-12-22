"""
A Catalog's spec, from its row, and the lookups of its items, modifier groups and options by id.

A :class:`~smarter.apps.frontoffice.catalog.models.Catalog` row keeps its manifest's lists as JSON, with prices as decimal
strings. :func:`spec_of` turns the row back into the manifest's model,
:class:`~smarter.apps.frontoffice.catalog.manifest.models.catalog.spec.SAMCatalogSpec`, which validates it again and makes
every price a :class:`~decimal.Decimal`. The rest of the package works only with that model, never with the row's
JSON, so that a price is never read as a string or a float by mistake.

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


def spec_of(catalog: Catalog) -> SAMCatalogSpec:
    """
    Return a Catalog's spec, as its manifest's model, from its row.

    :param catalog: The Catalog.
    :returns: The spec, whose prices are decimals.
    """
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
        if option.available:
            ids.append(option.id)
    return ", ".join(ids)


__all__ = [
    "groups_by_id",
    "items_by_id",
    "option_list",
    "option_named",
    "spec_of",
]
