"""
Catalog models.

- :class:`Catalog`: what a business sells, configured by a Catalog manifest.
"""

from django.db import models

from smarter.apps.core.account.models import MetaDataWithOwnershipModel
from smarter.lib.typing import SmarterDictType


class Catalog(MetaDataWithOwnershipModel):
    """
    What a business sells, for an LLMClient's orders: its categories, items, modifier groups and prices.

    The fields are set by the Catalog manifest's ``spec``. ``categories``, ``modifier_groups`` and ``items`` hold the
    manifest's lists as they were applied, with their manifest names, e.g. ``modifierGroups`` and ``maxQuantity``,
    without the fields that were left out. Prices are kept as decimal strings, e.g. ``"12.50"``, so that they stay
    exact.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Catalogs"
        constraints = [
            models.UniqueConstraint(fields=["user_profile", "name"], name="catalog_catalog_unique"),
        ]

    currency = models.CharField(max_length=3, default="USD", help_text="The ISO 4217 code of the prices' currency.")
    categories = models.JSONField(default=list, help_text="The sections of the menu, in the order shown.")
    modifier_groups = models.JSONField(default=list, help_text="The choices that change items, e.g. a size.")
    items = models.JSONField(default=list, help_text="What can be ordered.")

    @property
    def item_list(self) -> list[SmarterDictType]:
        """The items, or an empty list if ``items`` isn't one."""
        if not isinstance(self.items, list):
            return []
        return self.items


__all__ = ["Catalog"]
