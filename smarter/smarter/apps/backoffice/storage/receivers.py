"""
Django signal receivers of the storage app.

They remove the underlying storage when a Database or FileStore is deleted, and record the use of a resource when a
plugin accesses it. The module also registers the models whose changes invalidate the cached list views.
"""

from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone

from smarter.apps.backoffice.connection.models import SqlConnection
from smarter.apps.backoffice.llmtool.signals import (
    file_library_plugin_responded,
    sql_plugin_responded,
)
from smarter.apps.core.secret.models import Secret
from smarter.lib import logging
from smarter.lib.django.listview_cache import connect_listview_cache

from .lifecycle import used_long_ago
from .models import Database, FileStore
from .tasks.queue import (
    queue_record_storage_use,
    queue_remove_database,
    queue_remove_files,
)

logger = logging.getSmarterLogger(__name__)

# invalidate the cached list view pages when a row changes. See smarter.apps.core.account.api.web.listview.
connect_listview_cache("Database", "storage.Database", "storage.DatabaseScript")
connect_listview_cache("FileStore", "storage.FileStore")


@receiver(post_delete, sender=Database, dispatch_uid="storage_database_deleted")
def handle_database_deleted(sender, instance: Database, **kwargs) -> None:
    """
    Delete the resources that were provisioned for a Database, regardless of how the Database was deleted.

    The SqlConnection and the Secrets are deleted immediately. The deletion of the database itself is queued.

    :param sender: The Database model.
    :param instance: The deleted Database.
    :param kwargs: The signal's other arguments.
    """
    connection = SqlConnection.objects.filter(pk=instance.connection_id).first()
    secret_ids = [instance.owner_password_id]
    if connection is not None:
        secret_ids.append(connection.password_id)
        connection.delete()
    for secret in Secret.objects.filter(pk__in=[pk for pk in secret_ids if pk is not None]):
        secret.delete()
    if instance.database_name:
        queue_remove_database(instance.database_name)


@receiver(post_delete, sender=FileStore, dispatch_uid="storage_file_store_deleted")
def handle_file_store_deleted(sender, instance: FileStore, **kwargs) -> None:
    """
    Queue the removal of the files of a deleted FileStore.

    :param sender: The FileStore model.
    :param instance: The deleted FileStore.
    :param kwargs: The signal's other arguments.
    """
    if instance.folder:
        queue_remove_files(instance.folder)


@receiver(sql_plugin_responded, dispatch_uid="storage_sql_plugin_responded")
def handle_sql_plugin_responded(sender, plugin, **kwargs) -> None:
    """
    Record the use of a Database when a SqlPlugin that is connected to it returns a response.

    The update is queued only if the last use was recorded more than a day ago.

    :param sender: The plugin's class.
    :param plugin: The SqlPlugin.
    :param kwargs: The signal's other arguments.
    """
    connection_id = getattr(plugin.plugin_data, "connection_id", None)
    if connection_id is None:
        return
    database_ids = Database.objects.filter(connection_id=connection_id).filter(used_long_ago(timezone.now()))
    for database_id in database_ids.values_list("pk", flat=True):
        queue_record_storage_use("Database", database_id)


@receiver(file_library_plugin_responded, dispatch_uid="storage_file_library_plugin_responded")
def handle_file_library_plugin_responded(sender, plugin, **kwargs) -> None:
    """
    Record the use of a FileStore when a FileLibraryPlugin that is connected to it returns a response.

    The update is queued only if the last use was recorded more than a day ago.

    :param sender: The plugin's class.
    :param plugin: The FileLibraryPlugin.
    :param kwargs: The signal's other arguments.
    """
    file_store_id = getattr(plugin.plugin_data, "file_store_id", None)
    if file_store_id is None:
        return
    if FileStore.objects.filter(pk=file_store_id).filter(used_long_ago(timezone.now())).exists():
        queue_record_storage_use("FileStore", file_store_id)
