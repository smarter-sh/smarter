# pylint: disable=C0115
"""
The Django REST framework serializers of vectorstores, their documents and their snapshots.

The field names are camelCase in JSON. Related resources are given by name, and a Secret's value is never serialized.
The web console's list and the broker's ``get`` command use :class:`VectorstoreSerializer`.
"""

from django.urls import reverse
from rest_framework import serializers

from smarter.apps.backoffice.connection.models import ApiConnection
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.core.account.serializers import MetaDataWithOwnershipModelSerializer
from smarter.apps.core.secret.models import Secret
from smarter.lib.django.camel_case_serializer import (
    SmarterCamelCaseSerializer,
)

from .manifest.models.vectorstore.const import MANIFEST_KIND as VECTORSTORE_KIND
from .models import VectorstoreDocument, VectorstoreMeta, VectorstoreSnapshot


class VectorstoreSerializer(MetaDataWithOwnershipModelSerializer):
    """A vectorstore, read-only, with the numbers of its documents and snapshots, and the url of its manifest page."""

    connection: "serializers.SlugRelatedField[ApiConnection]" = serializers.SlugRelatedField(
        slug_field="name", read_only=True
    )
    embeddings_provider: "serializers.SlugRelatedField[Provider]" = serializers.SlugRelatedField(
        slug_field="name", read_only=True
    )
    api_key_secret: "serializers.SlugRelatedField[Secret]" = serializers.SlugRelatedField(
        slug_field="name", read_only=True
    )
    document_count = serializers.SerializerMethodField()
    snapshot_count = serializers.SerializerMethodField()
    manifest_url = serializers.SerializerMethodField()

    class Meta:
        model = VectorstoreMeta
        kind = VECTORSTORE_KIND
        # the deploy's progress is shown, modeled, by the REST api and the manifest's status.
        exclude = ["deployment"]

    def get_fields(self):
        """
        Return the serializer's fields, all of them read-only.

        :returns: The fields, by name.
        """
        fields = super().get_fields()
        for field in fields.values():
            field.read_only = True
        return fields

    def get_document_count(self, obj: VectorstoreMeta) -> int:
        """
        Return the number of the vectorstore's documents.

        :param obj: The vectorstore.
        :returns: The number, whatever the documents' status.
        """
        return obj.documents.count()  # type: ignore[attr-defined]

    def get_snapshot_count(self, obj: VectorstoreMeta) -> int:
        """
        Return the number of the vectorstore's snapshots.

        :param obj: The vectorstore.
        :returns: The number, whatever the snapshots' status.
        """
        return obj.snapshots.count()  # type: ignore[attr-defined]

    def get_manifest_url(self, obj: VectorstoreMeta) -> str:
        """
        Return the url of the vectorstore's manifest page in the web console.

        :param obj: The vectorstore.
        :returns: The url's path.
        """
        # pylint: disable=C0415
        from .urls import VectorstoreReverseNames

        return reverse(
            f"{VectorstoreReverseNames.namespace}:{VectorstoreReverseNames.detailview}",
            kwargs={"hashed_id": obj.hashed_id},
        )


class VectorstoreDocumentSerializer(SmarterCamelCaseSerializer):
    """A document of a vectorstore, read-only and without its content."""

    hashed_id = serializers.CharField(read_only=True)

    class Meta:
        model = VectorstoreDocument
        exclude = ["content", "vectorstore"]
        read_only_fields = [f.name for f in VectorstoreDocument._meta.fields]  # pylint: disable=W0212


class VectorstoreSnapshotSerializer(SmarterCamelCaseSerializer):
    """A snapshot of a vectorstore, read-only."""

    hashed_id = serializers.CharField(read_only=True)

    class Meta:
        model = VectorstoreSnapshot
        exclude = ["vectorstore"]
        read_only_fields = [f.name for f in VectorstoreSnapshot._meta.fields]  # pylint: disable=W0212


__all__ = ["VectorstoreDocumentSerializer", "VectorstoreSerializer", "VectorstoreSnapshotSerializer"]
