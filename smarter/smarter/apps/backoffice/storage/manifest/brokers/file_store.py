"""Smarter API FileStore Manifest handler."""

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
    """Broker for FileStore manifests: an app's own private folder of files (ADR-054)."""

    ORMMetaModelClass = FileStore
    model = FileStore
    _pydantic_model = SAMFileStore
    metadata_class = SAMFileStoreMetadata
    largest_limit_setting = "app_storage_files_max_mb"

    @property
    def SerializerClass(self) -> type[ModelSerializer]:
        """The Django ORM model serializer class for the FileStore."""
        return FileStoreSerializer

    @property
    def kind(self) -> str:
        """The manifest kind: FileStore."""
        return MANIFEST_KIND

    @classmethod
    def dependents(cls, instance: FileStore) -> SAMDependents:
        """Return the resources that use a FileStore: the FileLibraryPlugins whose source it is.

        :param instance: The FileStore.
        :return: The FileLibraryPlugins.
        :rtype: SAMDependents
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
        """Return the resources that a FileStore uses: none.

        :param instance: The FileStore.
        :return: An empty list.
        :rtype: SAMDependents
        """
        return []


__all__ = ["SAMFileStoreBroker"]
