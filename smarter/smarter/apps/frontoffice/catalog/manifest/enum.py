"""The enumeration of a Catalog manifest: how the option that a customer picks changes an item's price."""

from smarter.lib.manifest.enum import SmarterEnumAbstract


class SAMCatalogPricing(SmarterEnumAbstract):
    """
    How the option that a customer picks in a modifier group changes an item's price.

    - ``add``: the option's price is added to the item's, e.g. a topping.
    - ``replace``: the option's price is the item's price, e.g. a pizza's size. Such a group takes exactly one pick,
      and an item has one such group at most.
    """

    ADD = "add"
    REPLACE = "replace"


__all__ = ["SAMCatalogPricing"]
