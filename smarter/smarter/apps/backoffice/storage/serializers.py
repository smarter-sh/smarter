# pylint: disable=missing-class-docstring
"""Serializers of the storage app."""

from django.urls import reverse
from rest_framework import serializers

from smarter.apps.core.account.serializers import MetaDataWithOwnershipModelSerializer

from .manifest.models.database.const import MANIFEST_KIND as DATABASE_KIND
from .manifest.models.file_store.const import MANIFEST_KIND as FILE_STORE_KIND
from .models import Database, FileStore, StoredData


class StoredDataSerializer(MetaDataWithOwnershipModelSerializer):
    """What the Database and FileStore lists have in common.

    All fields are read only.
    """

    manifest_url = serializers.SerializerMethodField()
    limit_bytes = serializers.ReadOnlyField()
    percent_used = serializers.ReadOnlyField()
    deletes_on = serializers.ReadOnlyField()
    ready = serializers.ReadOnlyField(source="is_ready")
    rfc1034_compliant_name = serializers.ReadOnlyField()

    def get_fields(self):
        """
        Return the serializer's fields, all made read-only.

        :returns: The fields, by name.
        """
        fields = super().get_fields()
        for field in fields.values():
            field.read_only = True
        return fields

    def detail_view_name(self) -> str:
        """
        Return the url name of the kind's manifest page.

        :returns: The name, of the app's reverse names.
        """
        raise NotImplementedError

    def get_manifest_url(self, obj: StoredData) -> str:
        """The URL of the resource's detail view, which renders its manifest."""
        # pylint: disable=C0415
        from .urls import StorageReverseNames

        view_name = f"{StorageReverseNames.namespace}:{self.detail_view_name()}"
        return reverse(view_name, kwargs={"hashed_id": obj.hashed_id})


class DatabaseSerializer(StoredDataSerializer):
    """Serializer for the Database model.

    It names the Secret with the owner's password, and never shows a password.
    """

    connection_name = serializers.SerializerMethodField()
    owner_password_secret = serializers.SerializerMethodField()
    owner_username = serializers.ReadOnlyField()

    class Meta:
        model = Database
        kind = DATABASE_KIND
        exclude = ["connection", "owner_password"]

    def detail_view_name(self) -> str:
        """Return the url name of a Database's manifest page."""
        # pylint: disable=C0415
        from .urls import StorageReverseNames

        return StorageReverseNames.database_detailview

    def get_connection_name(self, obj: Database) -> str:
        """The name of the SqlConnection with the app's login, or empty until the database exists."""
        return obj.connection.name if obj.connection else ""

    def get_owner_password_secret(self, obj: Database) -> str:
        """The name of the Secret with the owner's password, or empty until the database exists."""
        return obj.owner_password.name if obj.owner_password else ""


class FileStoreSerializer(StoredDataSerializer):
    """Serializer for the FileStore model."""

    class Meta:
        model = FileStore
        kind = FILE_STORE_KIND
        exclude = ["folder"]

    def detail_view_name(self) -> str:
        """Return the url name of a FileStore's manifest page."""
        # pylint: disable=C0415
        from .urls import StorageReverseNames

        return StorageReverseNames.file_store_detailview


__all__ = ["DatabaseSerializer", "FileStoreSerializer"]
