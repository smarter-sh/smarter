# pylint: disable=missing-class-docstring
"""Catalog serializers."""

from django.urls import reverse
from rest_framework import serializers

from smarter.apps.core.account.serializers import MetaDataWithOwnershipModelSerializer
from smarter.apps.frontoffice.catalog.manifest.models.catalog.const import (
    MANIFEST_KIND as CATALOG_KIND,
)

from .models import Catalog


class CatalogSerializer(MetaDataWithOwnershipModelSerializer):
    """Serializer for the smarter.apps.frontoffice.catalog.models.Catalog model.

    All fields are read only.
    """

    manifest_url = serializers.SerializerMethodField()
    item_count = serializers.SerializerMethodField()
    ready = serializers.ReadOnlyField()
    rfc1034_compliant_name = serializers.ReadOnlyField()

    class Meta:
        model = Catalog
        kind = CATALOG_KIND
        fields = "__all__"

    def get_fields(self):
        """
        Return the serializer's fields, all made read-only.

        :returns: The fields, by name.
        """
        fields = super().get_fields()
        for field in fields.values():
            field.read_only = True
        return fields

    def get_item_count(self, obj: Catalog) -> int:
        """The number of the Catalog's items, which its list shows."""
        return len(obj.item_list)

    def get_manifest_url(self, obj: Catalog) -> str:
        """The URL of the Catalog's detail view, which renders its manifest."""
        # pylint: disable=C0415
        from .urls import CatalogReverseNames

        return reverse(
            f"{CatalogReverseNames.namespace}:{CatalogReverseNames.detailview}", kwargs={"hashed_id": obj.hashed_id}
        )


__all__ = ["CatalogSerializer"]
