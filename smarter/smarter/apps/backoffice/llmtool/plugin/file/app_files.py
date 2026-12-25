"""
What a FileLibraryPlugin does with an app's own files, in its FileStore (ADR-054).

A plugin whose source is ``fileStore`` finds files as any other does, or, by its manifest's ``access``, saves them or
deletes them. The LLM passes the file's path and its text, and learns whether it worked: a refusal, e.g. of a file that
doesn't fit, is an answer that the LLM can act on, never an exception.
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
"""What the LLM is told when the storage fails, whose own error may name the bucket."""

SAVE_HELP = (
    "Saves a text file, in place of the one that has the same path, if any. Pass the whole file. The answer says "
    "whether a file was replaced, or why nothing was saved."
)
"""What the LLM is told about a plugin that writes."""

DELETE_HELP = "Deletes a file. The answer says whether it was deleted, or why it wasn't."
"""What the LLM is told about a plugin that deletes."""


def changes_files(plugin_data: "PluginDataFileLibrary") -> bool:
    """
    Return whether a plugin saves or deletes files, rather than finds them.

    :param plugin_data: The plugin's configuration.
    :returns: True if it does.
    """
    return plugin_data.access != FileLibraryAccess.READ.value


def description(plugin_data: "PluginDataFileLibrary") -> str:
    """
    Return the tool description of a plugin that changes files.

    :param plugin_data: The plugin's configuration.
    :returns: The manifest's description, and how to call the tool.
    """
    help_text = SAVE_HELP if plugin_data.access == FileLibraryAccess.WRITE.value else DELETE_HELP
    return f"{(plugin_data.description or '').strip()} {help_text}".strip()


def parameters(plugin_data: "PluginDataFileLibrary") -> SmarterDictType:
    """
    Return the parameters of the function of a plugin that changes files, as a JSON Schema.

    :param plugin_data: The plugin's configuration.
    :returns: The file's path, and, to save it, its content.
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
    Return the FileStore of a plugin.

    It is read from the database, because the plugin's configuration is cached, and may hold one whose files are gone.

    :param plugin_data: The plugin's configuration.
    :returns: The FileStore.
    :raises AppStorageRefusedError: If it was deleted.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.storage.models import FileStore

    file_store = FileStore.objects.filter(pk=plugin_data.file_store_id).first()
    if file_store is None:
        raise AppStorageRefusedError("The file store that held these files was deleted.")
    return file_store


def save(plugin_data: "PluginDataFileLibrary", path: str, content: object) -> SmarterDictType:
    """
    Save a text file, for :func:`change`.

    :param plugin_data: The plugin's configuration.
    :param path: The file's path.
    :param content: Its text.
    :returns: The path, and whether a file was replaced.
    :raises AppStorageRefusedError: If the text is missing or too long, or the file can't be saved.
    """
    if not isinstance(content, str) or len(content) > MAX_SAVED_CHARACTERS:
        raise AppStorageRefusedError(f"content must be text, of at most {MAX_SAVED_CHARACTERS} characters.")
    replaced = files.save_file(file_store_of(plugin_data), path, content.encode("utf-8"), content_type_of(path))
    return {"saved": path, "replaced": replaced}


def change(plugin_data: "PluginDataFileLibrary", arguments: SmarterDictType) -> SmarterDictType:
    """
    Save or delete a file, as the plugin's ``access`` says.

    :param plugin_data: The plugin's configuration.
    :param arguments: What the LLM passed: ``path``, and ``content`` to save.
    :returns: What was done, or an ``error`` that the LLM can act on.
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
