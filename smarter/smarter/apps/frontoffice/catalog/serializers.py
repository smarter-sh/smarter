# pylint: disable=missing-class-docstring
"""The serializer of a Catalog, for the web console's list of Catalogs and the cli's ``get`` command."""

from django.urls import reverse
from rest_framework import serializers

from smarter.apps.core.account.serializers import MetaDataWithOwnershipModelSerializer

from .manifest.models.catalog.const import MANIFEST_KIND as CATALOG_KIND
from .models import Catalog


class CatalogSerializer(MetaDataWithOwnershipModelSerializer):
    """Serialize a :class:`~smarter.apps.frontoffice.catalog.models.Catalog`, whose fields are all read-only."""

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
        """
        Return the number of a Catalog's items, which its list shows.

        :param obj: The Catalog.
        :returns: The number of items.
        """
        return len(obj.item_list)

    def get_manifest_url(self, obj: Catalog) -> str:
        """
        Return the url of a Catalog's page in the web console, which shows its manifest.

        :param obj: The Catalog.
        :returns: The path, without the host.
        """
        # pylint: disable=C0415
        from .urls import CatalogReverseNames

        return reverse(
            f"{CatalogReverseNames.namespace}:{CatalogReverseNames.detailview}", kwargs={"hashed_id": obj.hashed_id}
        )


__all__ = ["CatalogSerializer"]
