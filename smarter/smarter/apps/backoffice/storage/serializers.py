# pylint: disable=missing-class-docstring
"""
Django REST Framework serializers of the storage app.

They provide the rows of the web console's Database and FileStore lists, and the output of the ``get`` command of the
kinds' brokers. All of their fields are read only, because the resources are changed by applying manifests.
"""

from django.urls import reverse
from rest_framework import serializers

from smarter.apps.core.account.serializers import MetaDataWithOwnershipModelSerializer

from .manifest.models.database.const import MANIFEST_KIND as DATABASE_KIND
from .manifest.models.file_store.const import MANIFEST_KIND as FILE_STORE_KIND
from .models import Database, FileStore, StoredData


class StoredDataSerializer(MetaDataWithOwnershipModelSerializer):
    """
    Base class for the Database and FileStore serializers.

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
        Return the serializer's fields, all of which are made read only.

        :returns: The fields, keyed by name.
        """
        fields = super().get_fields()
        for field in fields.values():
            field.read_only = True
        return fields

    def detail_view_name(self) -> str:
        """
        Return the URL name of the kind's manifest page.

        :returns: The URL name, as defined in ``StorageReverseNames``, without its namespace.
        """
        raise NotImplementedError

    def get_manifest_url(self, obj: StoredData) -> str:
        """
        Return the URL of the resource's manifest page in the web console.

        :param obj: The Database or FileStore.
        :returns: The path of the page, without a scheme or host.
        """
        # pylint: disable=C0415
        from .urls import StorageReverseNames

        view_name = f"{StorageReverseNames.namespace}:{self.detail_view_name()}"
        return reverse(view_name, kwargs={"hashed_id": obj.hashed_id})


class DatabaseSerializer(StoredDataSerializer):
    """
    Serializer for the Database model.

    It includes the name of the Secret that holds the owner's password, but never a password itself.
    """

    connection_name = serializers.SerializerMethodField()
    owner_password_secret = serializers.SerializerMethodField()
    owner_username = serializers.ReadOnlyField()

    class Meta:
        model = Database
        kind = DATABASE_KIND
        exclude = ["connection", "owner_password"]

    def detail_view_name(self) -> str:
        """
        Return the URL name of the Database manifest page.

        :returns: The URL name, without its namespace.
        """
        # pylint: disable=C0415
        from .urls import StorageReverseNames

        return StorageReverseNames.database_detailview

    def get_connection_name(self, obj: Database) -> str:
        """
        Return the name of the SqlConnection that holds the app's login.

        :param obj: The Database.
        :returns: The name, or an empty string if the Database has no SqlConnection.
        """
        return obj.connection.name if obj.connection else ""

    def get_owner_password_secret(self, obj: Database) -> str:
        """
        Return the name of the Secret that holds the owner's password.

        :param obj: The Database.
        :returns: The name, or an empty string if the Database has no such Secret.
        """
        return obj.owner_password.name if obj.owner_password else ""


class FileStoreSerializer(StoredDataSerializer):
    """Serializer for the FileStore model."""

    class Meta:
        model = FileStore
        kind = FILE_STORE_KIND
        exclude = ["folder"]

    def detail_view_name(self) -> str:
        """
        Return the URL name of the FileStore manifest page.

        :returns: The URL name, without its namespace.
        """
        # pylint: disable=C0415
        from .urls import StorageReverseNames

        return StorageReverseNames.file_store_detailview


__all__ = ["DatabaseSerializer", "FileStoreSerializer"]
