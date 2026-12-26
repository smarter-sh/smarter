"""
Write operations of a FileLibraryPlugin on the files in an app's FileStore (ADR-054).

A plugin whose source is ``fileStore`` either finds files, as a plugin with any other source does, or saves or deletes
them, depending on the ``access`` in its manifest. This module implements saving and deleting: the tool's description
and parameters, and its execution (:func:`change`).

The LLM passes a file's path and, to save the file, its text. An operation that is refused, e.g. because the file would
exceed the FileStore's limit, returns an error message to which the LLM can respond, rather than raising an exception.
"""

from typing import TYPE_CHECKING

from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.const import (
    MAX_SAVED_CHARACTERS,
)
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.enum import (
    FileLibraryAccess,
)
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.spec import (
    content_type_of,
)
from smarter.apps.backoffice.storage import files
from smarter.apps.backoffice.storage.const import MAX_FILE_PATH_LENGTH
from smarter.apps.backoffice.storage.exceptions import AppStorageRefusedError
from smarter.apps.core.infrastructure.exceptions import (
    InfrastructureNotReadyError,
    StorageServiceError,
)
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

if TYPE_CHECKING:
    from smarter.apps.backoffice.llmtool.models import PluginDataFileLibrary
    from smarter.apps.backoffice.storage.models import FileStore

logger = logging.getSmarterLogger(__name__)

UNAVAILABLE = "The files can't be reached at the moment. Nothing was changed."
"""The error returned to the LLM when the storage service fails.

It replaces the service's own error message, which may include the name of the bucket.
"""

SAVE_HELP = (
    "Saves a text file, in place of the one that has the same path, if any. Pass the whole file. The answer says "
    "whether a file was replaced, or why nothing was saved."
)
"""The usage instructions appended to the tool description of a plugin that saves files."""

DELETE_HELP = "Deletes a file. The answer says whether it was deleted, or why it wasn't."
"""The usage instructions appended to the tool description of a plugin that deletes files."""


def changes_files(plugin_data: "PluginDataFileLibrary") -> bool:
    """
    Return whether a plugin saves or deletes files, as opposed to finding them.

    :param plugin_data: The plugin's configuration.
    :returns: True if the plugin's ``access`` is anything other than ``read``.
    """
    return plugin_data.access != FileLibraryAccess.READ.value


def description(plugin_data: "PluginDataFileLibrary") -> str:
    """
    Return the tool description of a plugin that saves or deletes files.

    :param plugin_data: The plugin's configuration.
    :returns: The description from the manifest, followed by the usage instructions for the plugin's ``access``.
    """
    help_text = SAVE_HELP if plugin_data.access == FileLibraryAccess.WRITE.value else DELETE_HELP
    return f"{(plugin_data.description or '').strip()} {help_text}".strip()


def parameters(plugin_data: "PluginDataFileLibrary") -> SmarterDictType:
    """
    Return the JSON Schema of the tool parameters of a plugin that saves or deletes files.

    :param plugin_data: The plugin's configuration.
    :returns: The schema, with a ``path`` property and, for a plugin that saves files, a ``content`` property.
    """
    properties: SmarterDictType = {
        "path": {
            "type": "string",
            "maxLength": MAX_FILE_PATH_LENGTH,
            "description": "The file's folder, if any, and its name, e.g. forms/visit-7.txt.",
        }
    }
    if plugin_data.access == FileLibraryAccess.WRITE.value:
        properties["content"] = {
            "type": "string",
            "maxLength": MAX_SAVED_CHARACTERS,
            "description": "Everything that the file holds, as text.",
        }
    return {"type": "object", "properties": properties, "required": list(properties)}


def file_store_of(plugin_data: "PluginDataFileLibrary") -> "FileStore":
    """
    Return a plugin's FileStore, read from the database.

    The plugin's configuration is cached, and may therefore refer to a FileStore that has since been deleted.

    :param plugin_data: The plugin's configuration.
    :returns: The FileStore.
    :raises AppStorageRefusedError: If the FileStore has been deleted.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.storage.models import FileStore

    file_store = FileStore.objects.filter(pk=plugin_data.file_store_id).first()
    if file_store is None:
        raise AppStorageRefusedError("The file store that held these files was deleted.")
    return file_store


def save(plugin_data: "PluginDataFileLibrary", path: str, content: object) -> SmarterDictType:
    """
    Save a text file to a plugin's FileStore, replacing any existing file at the same path.

    :param plugin_data: The plugin's configuration.
    :param path: The file's path within the FileStore.
    :param content: The file's text, as passed by the LLM.
    :returns: The path, as ``saved``, and whether an existing file was replaced, as ``replaced``.
    :raises AppStorageRefusedError: If the content is missing, not text or too long, or the FileStore refuses the file.
    """
    if not isinstance(content, str) or len(content) > MAX_SAVED_CHARACTERS:
        raise AppStorageRefusedError(f"content must be text, of at most {MAX_SAVED_CHARACTERS} characters.")
    replaced = files.save_file(file_store_of(plugin_data), path, content.encode("utf-8"), content_type_of(path))
    return {"saved": path, "replaced": replaced}


def change(plugin_data: "PluginDataFileLibrary", arguments: SmarterDictType) -> SmarterDictType:
    """
    Execute a tool call that saves or deletes a file, according to the plugin's ``access``.

    :param plugin_data: The plugin's configuration.
    :param arguments: The arguments passed by the LLM: ``path`` and, to save a file, ``content``.
    :returns: The outcome, or a dict with an ``error`` message for the LLM if the operation was refused or failed.
    """
    try:
        path = files.clean_path(str(arguments.get("path") or ""))
        if not plugin_data.permits(path):
            raise AppStorageRefusedError("Files of this type aren't allowed here.")
        if plugin_data.access == FileLibraryAccess.WRITE.value:
            return save(plugin_data, path, arguments.get("content"))
        files.delete_file(file_store_of(plugin_data), path)
        return {"deleted": path}
    except AppStorageRefusedError as e:
        return {"error": e.message}
    except (StorageServiceError, InfrastructureNotReadyError) as e:
        logger.warning("plugin %s could not change a file: %s", plugin_data.plugin_id, e)
        return {"error": UNAVAILABLE}


__all__ = ["change", "changes_files", "description", "file_store_of", "parameters"]
