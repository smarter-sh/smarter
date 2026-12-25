"""Smarter API Database Manifest handler."""

from rest_framework.serializers import ModelSerializer

from smarter.apps.backoffice.storage.manifest.models.database.const import MANIFEST_KIND
from smarter.apps.backoffice.storage.manifest.models.database.metadata import (
    SAMDatabaseMetadata,
)
from smarter.apps.backoffice.storage.manifest.models.database.model import SAMDatabase
from smarter.apps.backoffice.storage.manifest.models.database.status import (
    SAMDatabaseStatusScript,
)
from smarter.apps.backoffice.storage.models import Database, DatabaseScript
from smarter.apps.backoffice.storage.serializers import DatabaseSerializer
from smarter.apps.core.manifest.broker import SAMDependents
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.lib.typing import SmarterDictType

from .stored_data import SAMStoredDataBroker


class SAMDatabaseBroker(SAMStoredDataBroker[Database]):
    """
    Broker for Database manifests: an app's own MariaDB database (ADR-054).

    Applying one creates the database, two logins, a Secret with each login's password, and the SqlConnection that the
    app's SqlPlugins name.
    """

    ORMMetaModelClass = Database
    model = Database
    _pydantic_model = SAMDatabase
    metadata_class = SAMDatabaseMetadata
    largest_limit_setting = "app_storage_database_max_mb"

    @property
    def SerializerClass(self) -> type[ModelSerializer]:
        """The Django ORM model serializer class for the Database."""
        return DatabaseSerializer

    @property
    def kind(self) -> str:
        """The manifest kind: Database."""
        return MANIFEST_KIND

    @staticmethod
    def script_status(script: DatabaseScript) -> SmarterDictType:
        """
        Return what the status says of a script.

        :param script: The script.
        :returns: The script, without its SQL.
        """
        status = SAMDatabaseStatusScript(
            number=script.number,
            name=script.name,
            status=script.status,
            error=script.error or None,
            finishedAt=script.finished_at,
        )
        return status.model_dump()

    def status_fields(self, stored: Database) -> SmarterDictType:
        """
        Return the fields of a Database's status: where it is, its owner's login, its SqlConnection and its scripts.

        :param stored: The Database.
        :returns: The fields.
        """
        scripts = [self.script_status(script) for script in DatabaseScript.objects.filter(database=stored)]
        connection = stored.connection
        return {
            "databaseName": stored.database_name,
            "hostname": connection.hostname if connection else None,
            "port": connection.port if connection else None,
            "ownerUsername": stored.owner_username or None,
            "ownerPasswordSecret": stored.owner_password.name if stored.owner_password else None,
            "connection": connection.name if connection else None,
            "scripts": scripts,
        }

    @classmethod
    def dependents(cls, instance: Database) -> SAMDependents:
        """Return the resources that use a Database: the SqlPlugins that name its SqlConnection.

        :param instance: The Database.
        :return: The SqlPlugins.
        :rtype: SAMDependents
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.llmtool.models import PluginDataSql, PluginMeta

        plugin_ids = PluginDataSql.objects.filter(
            connection_id=instance.connection_id, connection__isnull=False
        ).values("plugin_id")
        return [(SAMKinds.SQL_PLUGIN.value, PluginMeta.objects.filter(id__in=plugin_ids))]

    @classmethod
    def references(cls, instance: Database) -> SAMDependents:
        """Return the resources that a Database uses: the SqlConnection and the Secret that were made for it.

        :param instance: The Database.
        :return: Its SqlConnection and its owner's Secret.
        :rtype: SAMDependents
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.connection.models import SqlConnection
        from smarter.apps.core.secret.models import Secret

        return [
            (SAMKinds.SQL_CONNECTION.value, SqlConnection.objects.filter(databases=instance)),
            (SAMKinds.SECRET.value, Secret.objects.filter(databases=instance)),
        ]


__all__ = ["SAMDatabaseBroker"]
