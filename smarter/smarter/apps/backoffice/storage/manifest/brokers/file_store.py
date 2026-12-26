"""
Broker for FileStore manifests (ADR-054).

The behavior shared with Databases is implemented in
:mod:`smarter.apps.backoffice.storage.manifest.brokers.stored_data`. This module adds the relationship between a
FileStore and the FileLibraryPlugins that use it.
"""

from rest_framework.serializers import ModelSerializer

from smarter.apps.backoffice.storage.manifest.models.file_store.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.storage.manifest.models.file_store.metadata import (
    SAMFileStoreMetadata,
)
from smarter.apps.backoffice.storage.manifest.models.file_store.model import (
    SAMFileStore,
)
from smarter.apps.backoffice.storage.models import FileStore
from smarter.apps.backoffice.storage.serializers import FileStoreSerializer
from smarter.apps.core.manifest.broker import SAMDependents
from smarter.apps.core.platform.sam.kinds import SAMKinds

from .stored_data import SAMStoredDataBroker


class SAMFileStoreBroker(SAMStoredDataBroker[FileStore]):
    """Broker for FileStore manifests, each of which describes the private file storage of an app (ADR-054)."""

    ORMMetaModelClass = FileStore
    model = FileStore
    _pydantic_model = SAMFileStore
    metadata_class = SAMFileStoreMetadata
    largest_limit_setting = "app_storage_files_max_mb"

    @property
    def SerializerClass(self) -> type[ModelSerializer]:
        """The Django REST Framework serializer class for the FileStore model."""
        return FileStoreSerializer

    @property
    def kind(self) -> str:
        """The manifest kind: FileStore."""
        return MANIFEST_KIND

    @classmethod
    def dependents(cls, instance: FileStore) -> SAMDependents:
        """
        Return the resources that depend on a FileStore: the FileLibraryPlugins that use it as their source.

        :param instance: The FileStore.
        :returns: The FileLibraryPlugins.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.llmtool.models import (
            PluginDataFileLibrary,
            PluginMeta,
        )

        plugin_ids = PluginDataFileLibrary.objects.filter(file_store=instance).values("plugin_id")
        return [(SAMKinds.FILE_LIBRARY_PLUGIN.value, PluginMeta.objects.filter(id__in=plugin_ids))]

    @classmethod
    def references(cls, instance: FileStore) -> SAMDependents:
        """
        Return the resources that a FileStore references, of which there are none.

        :param instance: The FileStore.
        :returns: An empty list.
        """
        return []


__all__ = ["SAMFileStoreBroker"]
