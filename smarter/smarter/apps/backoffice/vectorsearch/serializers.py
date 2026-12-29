# pylint: disable=missing-class-docstring,W0212
"""Django REST Framework serializers of the vectorsearch app."""

from django.urls import reverse
from rest_framework import serializers

from smarter.apps.core.account.serializers import MetaDataWithOwnershipModelSerializer

from .manifest.models.vectorsearch.const import MANIFEST_KIND as VECTORSEARCH_KIND
from .models import Vectorsearch


class VectorsearchSerializer(MetaDataWithOwnershipModelSerializer):
    """
    Serializer for the Vectorsearch model, for the web console's list and the REST api.

    All of its fields are read only.
    """

    manifest_url = serializers.SerializerMethodField()

    class Meta:
        model = Vectorsearch
        kind = VECTORSEARCH_KIND
        fields = "__all__"

    def get_fields(self):
        """
        Return the serializer's fields, all of them read-only.

        :returns: The fields, by name.
        """
        fields = super().get_fields()
        for field in fields.values():
            field.read_only = True
        return fields

    def get_manifest_url(self, obj: Vectorsearch) -> str:
        """
        Return the URL of the Vectorsearch's manifest page in the web console.

        :param obj: The Vectorsearch.
        :returns: The path of the page, without a scheme or host.
        """
        # pylint: disable=C0415
        from .urls import VectorsearchReverseNames

        return reverse(
            f"{VectorsearchReverseNames.namespace}:{VectorsearchReverseNames.detailview}",
            kwargs={"hashed_id": obj.hashed_id},
        )


__all__ = [
    "VectorsearchSerializer",
]
