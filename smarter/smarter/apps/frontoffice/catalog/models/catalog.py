"""The Catalog model: what a business sells, configured by a manifest, or loaded from the operator's own systems."""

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

    A Catalog with a ``source`` gets them from the operator's systems instead: each load replaces them, and records
    when it happened, or why it failed, in which case the Catalog keeps its last good contents. See
    :mod:`smarter.apps.frontoffice.catalog.sources`.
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
    source = models.JSONField(
        null=True,
        blank=True,
        default=None,
        help_text=(
            "Where Smarter loads the categories, modifier groups and items from, as the manifest's spec.source names "
            "it, or empty if the manifest lists them."
        ),
    )
    loaded_at = models.DateTimeField(
        null=True, blank=True, help_text="When the contents were last loaded from the source, successfully."
    )
    load_error = models.TextField(
        blank=True, default="", help_text="Why the last load from the source failed, or empty if it succeeded."
    )
    next_load_at = models.DateTimeField(
        null=True, blank=True, db_index=True, help_text="When the Catalog is next loaded from its source."
    )

    @property
    def is_loaded(self) -> bool:
        """Whether the Catalog has its contents: from its manifest, or from at least one load of its source."""
        if self.source is None:
            return True
        loaded = self.loaded_at is not None
        return loaded

    @property
    def item_list(self) -> list[SmarterDictType]:
        """The items, or an empty list if ``items`` isn't one."""
        if not isinstance(self.items, list):
            return []
        return self.items


__all__ = ["Catalog"]
