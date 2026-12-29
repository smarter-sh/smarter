"""
A Plugin that shows files from an operator's own storage: images, slides, handouts and documents (ADR-040).

.. note::

    This is a complex AI resource that exists within the following class hierarchy

    1. The operator's storage: an S3 bucket, and the IAM role in their AWS account through which Smarter reads it, or a
       folder of a cloud drive, e.g. Dropbox, OneDrive or Google Drive
       (:mod:`smarter.apps.backoffice.llmtool.plugin.file.drives`).
    2. Smarter Secret: optionally, the private key that signs the urls of a CloudFront distribution in front of a
       bucket, or a drive's OAuth client secret and tokens, or its service account's key.
    3. Smarter FileLibrary Plugin: which files the LLM may show, and how it chooses them.
    4. Smarter LLMClient: The prompting resource (LLMClient, Agent, Workflow unit, etcetera) that includes the plugin.

.. note::

    The files stay in the operator's storage: Smarter never copies them. A tool call works like this:

    - Smarter lists the files under the manifest's prefix, by assuming the operator's IAM role with the external id that
      it generated for the plugin. The listing is cached for the manifest's ``cacheTtl``.
    - The manifest's filters keep the files with permitted extensions and content types, and the words that the LLM
      passes, if any, keep the files whose names and folders contain them.
    - The ``selection`` rule chooses up to ``count`` of them: at random, the newest or oldest, or by how often they were
      shown or opened in every chat of the plugin.
    - Each file is returned with its name, type and a link to Smarter, ``/files/<token>/``, and recorded as shown in the
      chat session. The LLM shows an image with Markdown's image syntax, and links to any other file.
    - Opening a link records the open, then redirects the browser to a url that S3, CloudFront or the drive, e.g.
      Dropbox, signs for a few minutes, or, for a drive that streams, e.g. OneDrive or Google Drive, streams the file
      through Smarter. A link names its chat session, and stops working when the session is deleted, or after seven
      days.
"""

import os
import secrets
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any, Optional, Type, Union

from cache_results import cache_results
from django.conf import settings
from django.core import signing
from django.db.models import Count, Max
from smarter_types import SAMPluginClasses

from smarter.apps.backoffice.llmtool.chat_session import current_chat_session_id
from smarter.apps.backoffice.llmtool.manifest.enum import (
    SAMPluginCommonSpecSelectorKeyDirectiveValues,
    SAMPluginSpecKeys,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.metadata import (
    SAMPluginCommonMetadata,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.model import (
    SAMPluginCommon,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.spec import (
    SAMPluginCommonSpecPrompt,
    SAMPluginCommonSpecSelector,
)
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.const import (
    DOWNLOAD_SECONDS,
    LINK_SECONDS,
    MANIFEST_KIND,
    MAX_MATCH_LENGTH,
)
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.enum import (
    FileLibraryAccess,
    FileLibrarySelection,
)
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.model import (
    SAMFileLibraryPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.spec import (
    FileLibraryData,
    FileLibraryFileStoreSource,
    FileLibraryFilters,
    FileLibraryGoogleDriveSource,
    FileLibraryOAuthApp,
    FileLibraryOneDriveSource,
    FileLibraryS3Source,
    FileLibrarySource,
    SAMFileLibraryPluginSpec,
    content_type_of,
)
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.status import (
    SAMFileLibraryPluginStatus,
)
from smarter.apps.backoffice.llmtool.models import PluginDataFileLibrary
from smarter.apps.backoffice.llmtool.plugin.base import PluginBase, SmarterPluginError
from smarter.apps.backoffice.llmtool.plugin.request import (
    FILE_LIBRARY_PLUGIN_REQUEST_SIGNALS,
    PluginRequest,
)
from smarter.apps.backoffice.llmtool.serializers import PluginFileLibrarySerializer
from smarter.apps.backoffice.llmtool.signals import plugin_called, plugin_responded
from smarter.apps.backoffice.storage import files as stored_files
from smarter.apps.backoffice.storage.exceptions import AppStorageRefusedError
from smarter.apps.backoffice.storage.models import FileStore
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.infrastructure.exceptions import (
    InfrastructureNotReadyError,
    RemoteStorageServiceError,
    StorageServiceError,
)
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.apps.core.infrastructure.services.remote_storage import (
    RemoteCdn,
    RemoteFile,
)
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.secret.utils import usable_secret_value
from smarter.common.api import SmarterApiVersions
from smarter.common.conf import smarter_settings
from smarter.lib import json, logging
from smarter.lib.django import waffle
from smarter.lib.django.shortcuts import reverse
from smarter.lib.manifest.broker.error_classes import SAMBrokerNotFoundError
from smarter.lib.manifest.enum import SAMKeys
from smarter.lib.typing import SmarterDictType

from . import app_files
from .drives import (
    SmarterCloudDriveError,
    StreamedFile,
    cloud_drive,
)


# pylint: disable=W0613
def should_log(level):
    """
    Return whether this module logs: while the PLUGIN_LOGGING waffle switch is on.

    :param level: The level of the message, not used.
    :returns: True if the module's messages are logged.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PLUGIN_LOGGING)


base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)

S3_PROVIDER = "s3"
"""The storage, as the FileLibraryPlugin request lifecycle signals name it."""
FILE_LINK_VIEW_NAME = "file_library_file_view"
"""
The url name of :class:`~smarter.apps.backoffice.llmtool.views.file_library.FileLibraryFileView`, which opens a link.

It is ``ConsoleReverseNames.file_library_file`` in :mod:`smarter.urls.console`, which imports this module through the
view, so this module can't import it back.
"""
LINK_SALT = "smarter.apps.backoffice.llmtool.plugin.file.file_library.link"
"""The salt of a link's signature, so that no other signed value of Smarter is a valid link, and no link is anything else."""

LISTING_ERRORS = (
    RemoteStorageServiceError,
    StorageServiceError,
    InfrastructureNotReadyError,
    AppStorageRefusedError,
    SmarterCloudDriveError,
)
"""The errors of a storage whose files can't be listed, which return no files."""

_random = secrets.SystemRandom()


class SmarterFileLibraryPluginError(SmarterPluginError):
    """Raised when a FileLibraryPlugin can't be created, read or called."""


class SmarterFileLibraryListingError(SmarterFileLibraryPluginError):
    """Raised by a cached listing of the files that failed, so that failures are never cached."""


class FileLink:
    """
    A signed link to one file of a FileLibraryPlugin, in one chat session.

    The token holds the plugin's id, the file's key and the chat session's id, signed with Django's ``SECRET_KEY``, so
    that nobody can make one for another file, plugin or session. A cloud drive's file also has the drive's id of the
    file, by which Smarter opens it, and the content type that the drive reported.

    :param plugin_id: The id of the plugin's :class:`~smarter.apps.backoffice.llmtool.models.PluginMeta`.
    :param key: The file's key.
    :param chat_session_id: The id of the chat session's :class:`~smarter.apps.backoffice.prompt.models.Prompt`, or None
        outside a chat, e.g. in a test of the tool.
    :param file_id: The cloud drive's id of the file, or None in a bucket.
    :param content_type: The content type that the drive reported, or None to go by the key's extension.
    """

    def __init__(
        self,
        plugin_id: int,
        key: str,
        chat_session_id: Optional[int],
        file_id: Optional[str] = None,
        content_type: Optional[str] = None,
    ):
        self.plugin_id = plugin_id
        self.key = key
        self.chat_session_id = chat_session_id
        self.file_id = file_id
        self.content_type = content_type

    def token(self) -> str:
        """
        Return the link's signed token.

        :returns: A url-safe token, e.g. ``eyJwIjo0Miwia...:1s2Xc4:Ab3...``.
        """
        payload: SmarterDictType = {"p": self.plugin_id, "k": self.key, "s": self.chat_session_id}
        if self.file_id is not None:
            payload["i"] = self.file_id
        if self.content_type is not None:
            payload["t"] = self.content_type
        signed = signing.dumps(payload, salt=LINK_SALT, compress=True)
        return signed

    def url(self) -> str:
        """
        Return the link's absolute url, on the platform's own host, since the chat may be on any web page.

        :returns: The url, e.g. ``https://platform.example.com/files/<token>/``.
        """
        # a tool call on a deployed LLMClient's own host runs under smarter.urls.llmclients, which has none of the
        # web console's names, so the link is reversed against the console's urlconf.
        path = reverse(FILE_LINK_VIEW_NAME, urlconf=settings.ROOT_URLCONF, kwargs={"token": self.token()})
        base_url = smarter_settings.environment_url.rstrip("/")
        return f"{base_url}{path}"

    @classmethod
    def from_token(cls, token: str) -> "FileLink":
        """
        Read a link's token.

        :param token: The token, from the link's url.
        :returns: The link.
        :raises signing.BadSignature: If the token wasn't signed by Smarter, or is older than :data:`LINK_SECONDS`.
        """
        payload = signing.loads(token, salt=LINK_SALT, max_age=LINK_SECONDS)
        if not isinstance(payload, dict):
            raise signing.BadSignature("The link's token is not a link.")
        plugin_id = payload.get("p")
        key = payload.get("k")
        chat_session_id = payload.get("s")
        if not isinstance(plugin_id, int) or not isinstance(key, str):
            raise signing.BadSignature("The link's token is not a link.")
        if chat_session_id is not None and not isinstance(chat_session_id, int):
            raise signing.BadSignature("The link's token is not a link.")
        file_id = payload.get("i")
        content_type = payload.get("t")
        for optional in (file_id, content_type):
            if optional is not None and not isinstance(optional, str):
                raise signing.BadSignature("The link's token is not a link.")
        link = cls(
            plugin_id=plugin_id,
            key=key,
            chat_session_id=chat_session_id,
            file_id=file_id,
            content_type=content_type,
        )
        return link


def words_of(text: str) -> list[str]:
    """
    Return the words of a file's key, or of the LLM's request, in lower case.

    The separators of file names and folders count as spaces, so that ``slides/Week-1_intro.pdf`` is the words
    ``slides week 1 intro pdf``.

    :param text: The text.
    :returns: Its words.
    """
    lowered = text.lower()
    for separator in "/-_.,;:()[]{}":
        lowered = lowered.replace(separator, " ")
    words = lowered.split()
    return words


def matching_files(files: list[RemoteFile], match: str) -> list[RemoteFile]:
    """
    Return the files whose keys contain every word of a request, or else, the most of them.

    A word matches the start of one of the key's words, so ``slide`` matches ``slides``. When no file contains every
    word, the files that contain the most of them are returned, so that a request with one extra word still finds
    something.

    :param files: The files.
    :param match: The LLM's words, e.g. ``week 1 slides``.
    :returns: The matching files, in their order, or every file if the request has no words.
    """
    wanted = words_of(match[:MAX_MATCH_LENGTH])
    if not wanted:
        return files
    best_score = 0
    best: list[RemoteFile] = []
    for remote_file in files:
        key_words = words_of(remote_file.key)
        score = 0
        for word in wanted:
            for key_word in key_words:
                if key_word.startswith(word):
                    score += 1
                    break
        if score == 0:
            continue
        if score > best_score:
            best_score = score
            best = [remote_file]
        elif score == best_score:
            best.append(remote_file)
    return best


def s3_fields(s3: FileLibraryS3Source) -> SmarterDictType:
    """
    Return the model's fields of an S3 source.

    :param s3: The manifest's ``source.s3``.
    :returns: The bucket, region, prefix and role, and the CloudFront distribution, if any.
    """
    fields: SmarterDictType = {
        "bucket": s3.bucket,
        "region": s3.region,
        "prefix": s3.prefix,
        "role_arn": s3.roleArn,
    }
    if s3.cloudfront is not None:
        fields["cloudfront_domain"] = s3.cloudfront.domain
        fields["cloudfront_key_pair_id"] = s3.cloudfront.keyPairId
        fields["cloudfront_private_key_secret_name"] = s3.cloudfront.privateKey
    return fields


def oauth_app_fields(app: FileLibraryOAuthApp) -> SmarterDictType:
    """
    Return the model's fields of a cloud drive that signs in with OAuth, e.g. Dropbox.

    :param app: The manifest's source, e.g. ``source.dropbox``.
    :returns: The folder, the client id and the name of its secret's Secret.
    """
    fields: SmarterDictType = {
        "folder": app.folder,  # type: ignore[attr-defined]
        "oauth_client_id": app.clientId,
        "oauth_client_secret_secret_name": app.clientSecret,
    }
    return fields


def one_drive_fields(one_drive: FileLibraryOneDriveSource) -> SmarterDictType:
    """
    Return the model's fields of a OneDrive source.

    :param one_drive: The manifest's ``source.oneDrive``.
    :returns: The OAuth app's fields, the drive, the folder's item and the tenant.
    """
    fields = oauth_app_fields(one_drive)
    fields["drive_id"] = one_drive.driveId or ""
    fields["item_id"] = one_drive.itemId or ""
    fields["tenant"] = one_drive.tenant
    return fields


def google_drive_fields(google_drive: FileLibraryGoogleDriveSource) -> SmarterDictType:
    """
    Return the model's fields of a Google Drive source.

    :param google_drive: The manifest's ``source.googleDrive``.
    :returns: The folder's id, and the name of the service account key's Secret.
    """
    fields: SmarterDictType = {
        "folder": google_drive.folderId,
        "service_account_key_secret_name": google_drive.serviceAccountKey,
    }
    return fields


def source_fields(source: FileLibrarySource) -> SmarterDictType:
    """
    Return the fields of :class:`PluginDataFileLibrary` that a manifest's source sets.

    :param source: The manifest's ``source``.
    :returns: The fields of its one source. The other fields keep their empty values.
    """
    if source.s3 is not None:
        return s3_fields(source.s3)
    if source.platform is not None:
        return {"prefix": source.platform.prefix}
    if source.dropbox is not None:
        return oauth_app_fields(source.dropbox)
    if source.oneDrive is not None:
        return one_drive_fields(source.oneDrive)
    if source.googleDrive is not None:
        return google_drive_fields(source.googleDrive)
    return {}


def file_store_fields(file_store: FileLibraryFileStoreSource, user_profile: Optional[UserProfile]) -> SmarterDictType:
    """
    Return the model's fields of a FileStore source.

    :param file_store: The manifest's ``source.fileStore``.
    :param user_profile: The plugin's owner, whose FileStore it is.
    :returns: The FileStore, and what the plugin does with its files.
    :raises SAMBrokerNotFoundError: If the owner has no such FileStore.
    """
    found = FileStore.objects.filter(user_profile=user_profile, name=file_store.name).first()
    if found is None:
        # the manifest's mistake, not a bug: the cli answers it with 404.
        raise SAMBrokerNotFoundError(
            message=f"source.fileStore: you have no FileStore {file_store.name}. Apply its manifest first.",
            thing=MANIFEST_KIND,
            command=SmarterJournalCliCommands.APPLY,
        )
    return {"file_store": found, "access": file_store.access}


class FileLibraryPlugin(PluginBase):
    """
    A plugin whose tool finds files in an operator's own storage, and returns links to them.

    The files are in an S3 bucket, which Smarter reads through an IAM role with an external id, or in one of the other
    sources that the manifest can name, e.g. a cloud drive. The manifest filters them by folder, extension and content
    type, and says how to choose among those that match: at random, by date, or by how often they were shown or opened.

    The links go through Smarter, so each file that is shown, and each that is opened, is recorded in the chat session.
    The tool's answers are therefore never cached.

    A teaching assistant finds a course's slides with it, and a sales assistant a product's brochures.

    See :class:`~smarter.apps.backoffice.llmtool.models.PluginDataFileLibrary`.
    """

    SAMPluginType = SAMFileLibraryPlugin
    # each result's links name the chat session, and the files it shows are recorded in it.
    answer_is_cacheable = False

    _manifest: Optional[SAMFileLibraryPlugin] = None
    _metadata_class: str = SAMPluginClasses.FILE_LIBRARY.value
    _plugin_data: Optional[PluginDataFileLibrary] = None
    _plugin_data_serializer: Optional[PluginFileLibrarySerializer] = None

    def __init__(
        self,
        *args,
        manifest: Optional[SAMPluginCommon] = None,
        **kwargs,
    ):
        """
        Initialize the plugin, from its manifest or from its database rows.

        :param args: The positional arguments of :class:`~smarter.apps.backoffice.llmtool.plugin.base.PluginBase`.
        :param manifest: The plugin's manifest, or None to load the plugin from its database rows.
        :param kwargs: The other keyword arguments of :class:`~smarter.apps.backoffice.llmtool.plugin.base.PluginBase`,
            e.g. ``plugin_id``.
        """
        super().__init__(*args, manifest=manifest, **kwargs)

    @property
    def kind(self) -> str:
        """
        Return the kind of the plugin's manifest.

        :returns: ``FileLibraryPlugin``.
        """
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMFileLibraryPlugin]:
        """
        Return the Pydantic model representation of the plugin manifest.

        If the manifest has not been set but the plugin is in a ready state, it is
        reconstructed from the Django ORM data, using :meth:`to_json`.

        :returns: The manifest, or ``None`` if unavailable.
        """
        if not self._manifest and self.ready:
            manifest_json = self.to_json()
            if manifest_json is not None:
                self._manifest = SAMFileLibraryPlugin(**manifest_json)  # type: ignore[call-arg]
        return self._manifest

    @property
    def plugin_data(self) -> Optional[PluginDataFileLibrary]:
        """
        Return the plugin data as a Django ORM instance.

        :returns: The file library configuration, or ``None`` if unavailable.
        """
        if self._plugin_data:
            return self._plugin_data
        if not self.plugin_meta:
            return None
        try:
            self._plugin_data = PluginDataFileLibrary.get_cached_object(plugin=self.plugin_meta)  # type: ignore[assignment]
            return self._plugin_data
        except PluginDataFileLibrary.DoesNotExist:
            logger.debug(
                "no existing PluginDataFileLibrary found in database for plugin_meta: %s",
                self.plugin_meta,
            )
        if self._manifest:
            # the Plugin exists in the database, AND we've received manifest data from the cli.
            plugin_data_django_model = self.plugin_data_django_model
            if plugin_data_django_model is None:
                raise SmarterPluginError(f"{self.formatted_class_name}.plugin_data() the manifest has no plugin data.")
            self._plugin_data = PluginDataFileLibrary(**plugin_data_django_model)
            self._plugin_data.save()
        return self._plugin_data

    @property
    def plugin_data_class(self) -> Type[PluginDataFileLibrary]:
        """Return the Django ORM class used for file library plugin data."""
        return PluginDataFileLibrary

    @property
    def plugin_data_serializer(self) -> PluginFileLibrarySerializer:
        """Return the serializer instance for the plugin's file library data."""
        if not self._plugin_data_serializer:
            self._plugin_data_serializer = PluginFileLibrarySerializer(self.plugin_data)
        return self._plugin_data_serializer

    @property
    def plugin_data_serializer_class(self) -> Type[PluginFileLibrarySerializer]:
        """Return the plugin data serializer class."""
        return PluginFileLibrarySerializer

    @property
    def plugin_data_django_model(self) -> Optional[SmarterDictType]:
        """
        Transform the Pydantic manifest into a Django ORM-compatible dictionary.

        The external id is left out: Smarter generates it when the plugin is first saved, and never changes it.

        :returns: A dictionary of :class:`PluginDataFileLibrary` fields, or ``None`` if the manifest is not available.
        """
        if not self._manifest:
            return None
        data: FileLibraryData = self._manifest.spec.fileLibraryData
        filters: FileLibraryFilters = data.filters
        retval: SmarterDictType = {
            "plugin": self.plugin_meta,
            "description": self._manifest.metadata.description,
            "source": data.source.source_type,
            "bucket": "",
            "region": "",
            "prefix": "",
            "role_arn": "",
            "cloudfront_domain": None,
            "cloudfront_key_pair_id": None,
            "cloudfront_private_key_secret_name": None,
            "folder": "",
            "drive_id": "",
            "item_id": "",
            "tenant": "",
            "oauth_client_id": "",
            "oauth_client_secret_secret_name": "",
            "service_account_key_secret_name": "",
            "file_store": None,
            "access": FileLibraryAccess.READ.value,
            "selection": data.selection,
            "extensions": list(filters.extensions or []),
            "content_types": list(filters.contentTypes or []),
            "limit": data.limit,
            "cache_ttl": data.cacheTtl,
        }
        if data.source.fileStore is not None:
            retval.update(file_store_fields(data.source.fileStore, self.user_profile))
        else:
            retval.update(source_fields(data.source))
        return retval

    @property
    def tool_description(self) -> str:
        """Return the tool description presented to the LLM: what the plugin does, and how to show its files."""
        plugin_data = self.plugin_data
        if not plugin_data:
            return ""
        if app_files.changes_files(plugin_data):
            return app_files.description(plugin_data)
        sentences = [plugin_data.description.strip()] if plugin_data.description else []
        sentences.append(
            "Returns a JSON list of files, each with its name, folder, type and url. Optionally, set match to words "
            "from the names or folders of the files you want, and count to how many."
        )
        sentences.append(
            "Show an image with Markdown's image syntax, ![name](url), and link to any other file, [name](url). "
            "Use each url exactly as it is: it is a link that works only in this chat."
        )
        return " ".join(sentences)

    @property
    def custom_tool(self) -> Optional[SmarterDictType]:  # type: ignore[override]
        """
        Return the plugin tool definition for OpenAI function calling.

        :returns: The tool definition, or ``None`` if the plugin is not ready.

        **Example:**

        .. code-block:: python

            tool = {
                "type": "function",
                "function": {
                    "name": "smarter_plugin_0000000042",
                    "description": "The course's slides. Returns a JSON list of files ...",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "match": {"type": "string", "maxLength": 200, "description": "..."},
                            "count": {"type": "integer", "minimum": 1, "maximum": 5, "description": "..."},
                        },
                        "required": [],
                    },
                },
            }
        """
        if not self.ready or not self.plugin_data:
            return None
        plugin_data = self.plugin_data
        if app_files.changes_files(plugin_data):
            return self.function_tool(app_files.parameters(plugin_data))
        properties: SmarterDictType = {
            "match": {
                "type": "string",
                "maxLength": MAX_MATCH_LENGTH,
                "description": "Optional. Words from the names or folders of the files you want, e.g. 'week 1 slides'.",
            },
            "count": {
                "type": "integer",
                "minimum": 1,
                "maximum": plugin_data.limit,
                "description": f"Optional. The most files to return. Defaults to {plugin_data.limit}.",
            },
        }
        return self.function_tool({"type": "object", "properties": properties, "required": []})

    def function_tool(self, parameters: SmarterDictType) -> SmarterDictType:
        """
        Return the plugin's function, with the parameters that it takes.

        :param parameters: The parameters, as a JSON Schema.
        :returns: The tool definition, in the OpenAI api's format.
        """
        return {
            "type": "function",
            "function": {
                "name": self.function_calling_identifier,
                "description": self.tool_description,
                "parameters": parameters,
            },
        }

    @classmethod
    def example_manifest(cls, kwargs: Optional[SmarterDictType] = None) -> SmarterDictType:
        """
        Return an example manifest of a FileLibraryPlugin, as JSON-compatible data.

        :param kwargs: Unused.
        :returns: The manifest.
        """
        metadata = SAMPluginCommonMetadata(
            name="course_slides",
            description="The slides and handouts of the course, by week.",
            version="0.1.0",
            tags=["files", "course"],
            annotations={
                "smarter.sh/created_by": "smarter_file_library_plugin_broker",
                "smarter.sh/plugin": "course_slides",
            },
            pluginClass=SAMPluginClasses.FILE_LIBRARY.value,
        )
        selector = SAMPluginCommonSpecSelector(
            directive=SAMPluginCommonSpecSelectorKeyDirectiveValues.SEARCHTERMS.value,
            searchTerms=["slides", "handout", "lecture", "week"],
        )
        prompt = SAMPluginCommonSpecPrompt(
            provider=smarter_settings.llm_default_provider,
            systemRole="You are a teaching assistant. When a student asks for course material, find it and link to it.",
            model=smarter_settings.llm_default_model,
            temperature=smarter_settings.llm_default_temperature,
            maxTokens=smarter_settings.llm_default_max_tokens,
        )
        source = FileLibrarySource(
            s3=FileLibraryS3Source(
                bucket="example-course-files",
                region="us-east-1",
                prefix="slides/",
                roleArn="arn:aws:iam::123456789012:role/smarter-file-library",
            )
        )
        spec = SAMFileLibraryPluginSpec(
            selector=selector,
            prompt=prompt,
            fileLibraryData=FileLibraryData(
                source=source,
                selection=FileLibrarySelection.NEWEST.value,
                filters=FileLibraryFilters(extensions=["pdf", "pptx"]),
                limit=5,
            ),
        )
        status = SAMFileLibraryPluginStatus(
            accountNumber="1234567890",
            username="example_user",
            recordLocator="abc123def456",
            created=datetime(2024, 1, 1, 0, 0, 0),
            modified=datetime(2024, 1, 1, 0, 0, 0),
            externalId="smarter-00000000000000000000000000000000",
            platformAccountId="000000000000",
        )
        sam_file_library_plugin = SAMFileLibraryPlugin(
            apiVersion=SmarterApiVersions.V1,
            kind=MANIFEST_KIND,
            metadata=metadata,
            spec=spec,
            status=status,
        )
        return json.loads(sam_file_library_plugin.model_dump_json())

    # -------------------------------------------------------------------------
    # tool calls
    # -------------------------------------------------------------------------
    def files(self, plugin_request: Optional[PluginRequest] = None) -> list[RemoteFile]:
        """
        List the plugin's files: those under its prefix in a bucket, or those of its folder in a cloud drive.

        The listing is cached for the plugin's ``cacheTtl`` seconds, keyed on everything that says where the files
        are, e.g. a bucket's name, region, prefix, role and external id, so a change to any of them lists the files
        again. A listing that fails is never cached.

        :param plugin_request: The tool call's request lifecycle signals, if any. Its authentication and failure
            signals are sent from here, and its ``cached`` is set.
        :returns: The files, or an empty list if the bucket or the drive can't be read.
        """
        plugin_data: PluginDataFileLibrary = self.plugin_data  # type: ignore[assignment]
        # whether the files were listed from the storage, rather than from the cache.
        executed: list[bool] = []
        try:
            if plugin_data.uses_file_store:
                retval = self.file_store_files(executed, plugin_request)
            elif plugin_data.uses_drive:
                retval = self.drive_files(executed, plugin_request)
            else:
                retval = self.bucket_files(executed, plugin_request)
        except SmarterFileLibraryListingError as e:
            if plugin_request:
                plugin_request.failed(error=str(e))
            return []
        if plugin_request:
            plugin_request.cached = not executed
        return retval

    def listed(
        self,
        provider: str,
        where: str,
        list_files: Callable[[], list[RemoteFile]],
        executed: list[bool],
        plugin_request: Optional[PluginRequest],
    ) -> list[RemoteFile]:
        """
        List the files from the storage, inside a cached listing, and send the authentication signals.

        :param provider: The storage, as the request lifecycle signals name it, e.g. ``s3`` or ``dropbox``.
        :param where: The storage's name, for the log, e.g. ``bucket example-course-files``.
        :param list_files: What lists the files.
        :param executed: A list to which a True is added, which tells :meth:`files` that the cache wasn't used.
        :param plugin_request: The tool call's request lifecycle signals, if any.
        :returns: The files.
        :raises SmarterFileLibraryListingError: If the storage can't be read, so that the failure isn't cached.
        """
        plugin_data: PluginDataFileLibrary = self.plugin_data  # type: ignore[assignment]
        executed.append(True)
        try:
            listed = list_files()
        except LISTING_ERRORS as e:
            base_logger.warning(
                "plugin %s could not list %s, and returns no files: %s %s",
                self.name,
                where,
                e,
                plugin_data.listing_failure_help,
            )
            if plugin_request:
                plugin_request.authentication_failed(provider=provider, error=str(e))
            raise SmarterFileLibraryListingError(str(e)) from e
        if plugin_request:
            plugin_request.authenticated(provider=provider)
        return listed

    def bucket_files(self, executed: list[bool], plugin_request: Optional[PluginRequest]) -> list[RemoteFile]:
        """
        List the files under the plugin's prefix in its bucket, through the operator's IAM role, cached.

        :param executed: See :meth:`listed`.
        :param plugin_request: The tool call's request lifecycle signals, if any.
        :returns: The files.
        :raises SmarterFileLibraryListingError: If the bucket can't be listed.
        """
        plugin_data: PluginDataFileLibrary = self.plugin_data  # type: ignore[assignment]
        bucket = plugin_data.remote_bucket

        @cache_results(timeout=plugin_data.cache_ttl)
        def list_bucket(
            name: str, region: Optional[str], prefix: str, role_arn: Optional[str], external_id: Optional[str]
        ) -> list[RemoteFile]:
            """
            List the files under a prefix of a bucket.

            The result is cached, for the plugin's ``cacheTtl``.

            :param name: The bucket's name.
            :param region: Its AWS region.
            :param prefix: The prefix.
            :param role_arn: The ARN of the operator's IAM role.
            :param external_id: The external id with which the role is assumed.
            :returns: The files.
            :raises SmarterFileLibraryListingError: If the bucket can't be listed.
            """

            def list_files() -> list[RemoteFile]:
                """
                List the files with the infrastructure's remote storage service.

                :returns: The files.
                """
                return infrastructure.remote_storage.list_files(bucket, prefix=prefix)

            return self.listed(S3_PROVIDER, f"bucket {name}", list_files, executed, plugin_request)

        retval = list_bucket(bucket.name, bucket.region, plugin_data.prefix, bucket.role_arn, bucket.external_id)
        return retval

    def file_store_files(self, executed: list[bool], plugin_request: Optional[PluginRequest]) -> list[RemoteFile]:
        """
        List the files of the plugin's FileStore.

        They are never cached, so a file shows as soon as it is saved.

        :param executed: See :meth:`listed`.
        :param plugin_request: The tool call's request lifecycle signals, if any.
        :returns: The files.
        :raises SmarterFileLibraryListingError: If the files can't be listed, e.g. the FileStore was deleted.
        """
        plugin_data: PluginDataFileLibrary = self.plugin_data  # type: ignore[assignment]

        def list_files() -> list[RemoteFile]:
            """
            List the files of the FileStore.

            :returns: The files.
            """
            return stored_files.list_files(app_files.file_store_of(plugin_data))

        return self.listed(plugin_data.source, "its FileStore", list_files, executed, plugin_request)

    def drive_files(self, executed: list[bool], plugin_request: Optional[PluginRequest]) -> list[RemoteFile]:
        """
        List the files of the plugin's folder in its cloud drive, and its subfolders, cached.

        The cache key holds ids and names only, never a token or a key: the plugin's id, its source, the folder, and
        the OAuth app or the service account key's Secret that it reads the drive with.

        :param executed: See :meth:`listed`.
        :param plugin_request: The tool call's request lifecycle signals, if any.
        :returns: The files.
        :raises SmarterFileLibraryListingError: If the drive can't be listed, e.g. the plugin isn't authorized.
        """
        plugin_data: PluginDataFileLibrary = self.plugin_data  # type: ignore[assignment]
        drive = cloud_drive(plugin_data)

        @cache_results(timeout=plugin_data.cache_ttl)
        def list_drive(
            plugin_id: int,
            source: str,
            folder: str,
            drive_id: str,
            item_id: str,
            oauth_client_id: str,
            service_account_key_secret_name: str,
        ) -> list[RemoteFile]:
            """
            List the files of a folder in a cloud drive. The result is cached, for the plugin's ``cacheTtl``.

            The parameters are the cache key. The enclosing ``drive`` reads the folder.

            :param plugin_id: The id of the plugin's data.
            :param source: The kind of drive.
            :param folder: The folder.
            :param drive_id: The drive's id.
            :param item_id: The id of the folder in the drive.
            :param oauth_client_id: The client id of the OAuth app.
            :param service_account_key_secret_name: The name of the Secret that holds the service account's key.
            :returns: The files.
            :raises SmarterFileLibraryListingError: If the drive can't be listed.
            """
            return self.listed(source, f"{drive.name} folder", drive.list_files, executed, plugin_request)

        retval = list_drive(
            plugin_data.pk,
            plugin_data.source,
            plugin_data.folder,
            plugin_data.drive_id,
            plugin_data.item_id,
            plugin_data.oauth_client_id,
            plugin_data.service_account_key_secret_name,
        )
        return retval

    def event_counts(self, event: str) -> dict[str, int]:
        """
        Return how many times each of the plugin's files had an event, in every chat session.

        :param event: ``shown`` or ``opened``.
        :returns: The counts, by file key. A file without events is absent.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.prompt.models import FileEvent

        rows = FileEvent.objects.filter(plugin=self.plugin_meta, event=event).values("key").annotate(count=Count("id"))
        counts: dict[str, int] = {}
        for row in rows:
            counts[row["key"]] = row["count"]
        return counts

    def last_opened(self) -> dict[str, datetime]:
        """
        Return when each of the plugin's files was last opened, in any chat session.

        :returns: The times, by file key. A file that was never opened is absent.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.prompt.models import FileEvent

        rows = (
            FileEvent.objects.filter(plugin=self.plugin_meta, event=FileEvent.Events.OPENED)
            .values("key")
            .annotate(last=Max("created_at"))
        )
        times: dict[str, datetime] = {}
        for row in rows:
            times[row["key"]] = row["last"]
        return times

    def select_files(self, files: list[RemoteFile], count: int) -> list[RemoteFile]:
        """
        Choose up to ``count`` files, by the plugin's selection rule.

        The files are shuffled first, so that files that the rule ranks alike, e.g. two that were never shown, come in
        a random order.

        :param files: The files that the filters and the LLM's words kept.
        :param count: How many to choose.
        :returns: The chosen files, in the order to show them.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.prompt.models import FileEvent

        plugin_data: PluginDataFileLibrary = self.plugin_data  # type: ignore[assignment]
        selection = plugin_data.selection
        ordered = list(files)
        _random.shuffle(ordered)
        if selection == FileLibrarySelection.NEWEST.value:
            ordered.sort(key=lambda remote_file: remote_file.last_modified, reverse=True)
        elif selection == FileLibrarySelection.OLDEST.value:
            ordered.sort(key=lambda remote_file: remote_file.last_modified)
        elif selection in (FileLibrarySelection.MOST_SHOWN.value, FileLibrarySelection.LEAST_SHOWN.value):
            shown = self.event_counts(FileEvent.Events.SHOWN)
            most_first = selection == FileLibrarySelection.MOST_SHOWN.value
            ordered.sort(key=lambda remote_file: shown.get(remote_file.key, 0), reverse=most_first)
        elif selection == FileLibrarySelection.MOST_OPENED.value:
            opened = self.event_counts(FileEvent.Events.OPENED)
            ordered.sort(key=lambda remote_file: opened.get(remote_file.key, 0), reverse=True)
        elif selection == FileLibrarySelection.RECENTLY_OPENED.value:
            last_opened = self.last_opened()
            never = datetime.min.replace(tzinfo=timezone.utc)
            ordered.sort(key=lambda remote_file: last_opened.get(remote_file.key, never), reverse=True)
        chosen = ordered[:count]
        return chosen

    def record_shown(self, files: list[RemoteFile], chat_session_id: Optional[int]) -> None:
        """
        Record each file as shown in the chat session.

        :param files: The files that the tool call returned.
        :param chat_session_id: The chat session's id, or None outside a chat, when nothing is recorded.
        """
        if chat_session_id is None or not files:
            return
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.prompt.models import FileEvent

        events = []
        for remote_file in files:
            event = FileEvent(
                prompt_id=chat_session_id,
                plugin=self.plugin_meta,
                key=remote_file.key,
                event=FileEvent.Events.SHOWN,
            )
            events.append(event)
        FileEvent.objects.bulk_create(events)

    def describe_file(self, remote_file: RemoteFile, chat_session_id: Optional[int]) -> SmarterDictType:
        """
        Describe a file for the LLM: its name, folder, type, size, date, and link.

        :param remote_file: The file.
        :param chat_session_id: The chat session's id, which the link names.
        :returns: The description.
        """
        plugin_meta_id: int = self.plugin_meta.id  # type: ignore[union-attr]
        link = FileLink(
            plugin_id=plugin_meta_id,
            key=remote_file.key,
            chat_session_id=chat_session_id,
            file_id=remote_file.id,
            content_type=remote_file.content_type,
        )
        folder, name = os.path.split(remote_file.key)
        content_type = remote_file.content_type
        if content_type is None:
            content_type = content_type_of(remote_file.key)
        description: SmarterDictType = {
            "name": name,
            "folder": folder,
            "type": content_type,
            "size": remote_file.size,
            "modified": remote_file.last_modified.isoformat(),
            "url": link.url(),
        }
        return description

    def find(
        self,
        match: Optional[str] = None,
        count: Any = None,
        plugin_request: Optional[PluginRequest] = None,
    ) -> list[SmarterDictType]:
        """
        Find files to show, and record them as shown in the current chat session.

        :param match: Words from the names or folders of the files wanted, or None for any file.
        :param count: How many files, up to the plugin's ``limit``, which is also the default.
        :param plugin_request: The tool call's request lifecycle signals, if any. See :py:meth:`files`.
        :returns: The files, each described by :py:meth:`describe_file`. Empty if none match, or the bucket can't be
            listed.
        """
        plugin_data: PluginDataFileLibrary = self.plugin_data  # type: ignore[assignment]
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            count = plugin_data.limit
        count = min(count, plugin_data.limit)
        permitted = []
        for remote_file in self.files(plugin_request=plugin_request):
            if plugin_data.permits(remote_file.key, remote_file.content_type):
                permitted.append(remote_file)
        matched = matching_files(permitted, match or "")
        chosen = self.select_files(matched, count)
        chat_session_id = current_chat_session_id()
        self.record_shown(chosen, chat_session_id)
        described = []
        for remote_file in chosen:
            description = self.describe_file(remote_file, chat_session_id)
            described.append(description)
        return described

    def cdn(self) -> Optional[RemoteCdn]:
        """
        Return the CloudFront distribution that serves the files, with its private key, if the plugin has one.

        The private key is read from a Secret that the plugin's owner may use.

        :returns: The distribution, or None if the files are served from S3.
        :raises SmarterFileLibraryPluginError: If the private key's Secret is missing or not readable.
        """
        plugin_data: PluginDataFileLibrary = self.plugin_data  # type: ignore[assignment]
        if not plugin_data.uses_cloudfront:
            return None
        name = plugin_data.cloudfront_private_key_secret_name or ""
        user = self.user or (self.user_profile.user if self.user_profile else None)
        value = usable_secret_value(name, user)
        if not value:
            raise SmarterFileLibraryPluginError(
                f"plugin {self.name} can't sign CloudFront urls: the Secret {name} of its private key is missing or "
                "not readable."
            )
        cdn = RemoteCdn(
            domain=plugin_data.cloudfront_domain,  # type: ignore[arg-type]
            key_pair_id=plugin_data.cloudfront_key_pair_id,  # type: ignore[arg-type]
            private_key=value,  # type: ignore[arg-type]
        )
        return cdn

    def download_url(self, key: str, file_id: Optional[str] = None) -> str:
        """
        Return a url that downloads one of the plugin's files for a few minutes, to which its link redirects.

        A bucket's url lasts :data:`DOWNLOAD_SECONDS`; a cloud drive that redirects, e.g. Dropbox, sets its own. The
        url is a credential, so it is never logged.

        :param key: The file's key.
        :param file_id: The cloud drive's id of the file, from the link, or None in a bucket.
        :returns: A url of the plugin's CloudFront distribution, if it has one, of S3, or of the drive.
        :raises SmarterFileLibraryPluginError: If the private key of the distribution can't be read, or a drive's
            link has no file id.
        :raises SmarterCloudDriveError: If the drive refuses, or streams its files instead.
        :raises RemoteStorageServiceError: If the url can't be made.
        """
        plugin_data: PluginDataFileLibrary = self.plugin_data  # type: ignore[assignment]
        if plugin_data.uses_file_store:
            file_store = app_files.file_store_of(plugin_data)
            return stored_files.download_url(file_store, key, expires_in=DOWNLOAD_SECONDS)
        if plugin_data.uses_drive:
            drive = cloud_drive(plugin_data)
            drive_url = drive.download_url(self.required_file_id(file_id))
            return drive_url
        cdn = self.cdn()
        if cdn is not None:
            url = infrastructure.remote_storage.cdn_url(cdn, key, expires_in=DOWNLOAD_SECONDS)
            return url
        filename = os.path.basename(key)
        url = infrastructure.remote_storage.download_url(
            plugin_data.remote_bucket,
            key,
            expires_in=DOWNLOAD_SECONDS,
            filename=filename,
            inline=True,
        )
        return url

    def stream_file(self, file_id: Optional[str]) -> StreamedFile:
        """
        Open one of the files of a cloud drive that streams them, e.g. OneDrive or Google Drive, for its link.

        :param file_id: The drive's id of the file, from the link.
        :returns: The file, open for reading, which the caller closes.
        :raises SmarterFileLibraryPluginError: If the link has no file id.
        :raises SmarterCloudDriveFileTooLargeError: If the file is too large to stream.
        :raises SmarterCloudDriveError: If the drive refuses, or redirects to its files instead.
        """
        plugin_data: PluginDataFileLibrary = self.plugin_data  # type: ignore[assignment]
        drive = cloud_drive(plugin_data)
        streamed = drive.stream(self.required_file_id(file_id))
        return streamed

    def required_file_id(self, file_id: Optional[str]) -> str:
        """
        Return a cloud drive's id of a file, which its link must carry.

        :param file_id: The id, from the link.
        :returns: The id.
        :raises SmarterFileLibraryPluginError: If the link has none, e.g. it was made before the plugin's source
            changed.
        """
        if not file_id:
            raise SmarterFileLibraryPluginError(f"plugin {self.name}: the link names no file of its drive.")
        return file_id

    def tool_call_fetch_plugin_response(
        self, function_args: Union[SmarterDictType, str, None]
    ) -> Union[SmarterDictType, list, str]:
        """
        Find files in response to a tool call.

        **Example tool call payload:**

        .. code-block:: python

            "arguments": "{\\"match\\": \\"week 1 slides\\", \\"count\\": 2}"

        **Example response:**

        .. code-block:: python

            [
                {
                    "name": "week-1.pdf",
                    "folder": "slides",
                    "type": "application/pdf",
                    "size": 482113,
                    "modified": "2026-09-01T12:00:00+00:00",
                    "url": "https://platform.example.com/files/eyJwIjo0Miwia.../",
                }
            ]

        :param function_args: The function arguments, as a dict or as the JSON string sent by OpenAI.
        :returns: A list of files. Empty if none match, or the bucket can't be listed.
        :raises SmarterFileLibraryPluginError: If the plugin is not ready, or has no data.

        Sends the FileLibraryPlugin request lifecycle signals, from ``file_library_plugin_request_started`` to
        ``file_library_plugin_request_completed``. See :py:mod:`smarter.apps.backoffice.llmtool.plugin.request`.
        """
        with PluginRequest(
            FILE_LIBRARY_PLUGIN_REQUEST_SIGNALS, sender=self.__class__, plugin=self, function_args=function_args
        ) as plugin_request:
            if not self.ready:
                raise SmarterFileLibraryPluginError(f"Plugin {self.name} is not in a ready state.")
            if not self.plugin_data:
                raise SmarterFileLibraryPluginError(f"Plugin {self.name} is not ready. Plugin data is not available.")

            if isinstance(function_args, str):
                try:
                    function_args = json.loads(function_args) if function_args.strip() else {}
                except json.JSONDecodeError:
                    function_args = {}
            if not isinstance(function_args, dict):
                function_args = {}
            match = function_args.get("match")
            if not isinstance(match, str):
                match = ""

            plugin_called.send(sender=self.tool_call_fetch_plugin_response, plugin=self, inquiry_type="files")
            retval: Union[SmarterDictType, list]
            if app_files.changes_files(self.plugin_data):
                retval = app_files.change(self.plugin_data, function_args)
            else:
                retval = self.find(match=match, count=function_args.get("count"), plugin_request=plugin_request)
            plugin_responded.send(
                sender=self.tool_call_fetch_plugin_response, plugin=self, inquiry_type="files", response=retval
            )
            if not plugin_request.has_failed:
                plugin_request.responded(response=retval, cached=plugin_request.cached, query=match)
            return retval

    def to_json(self, version: str = "v1") -> Optional[SmarterDictType]:
        """
        Serialize the FileLibraryPlugin to a JSON-compatible dictionary suitable for Pydantic import.

        :param version: The API version to use for serialization. Only "v1" is supported.
        :returns: A dictionary representing the plugin in JSON format, or ``None`` if the plugin is not ready.
        :raises SmarterPluginError: If an unsupported version is specified.
        """
        if not self.ready:
            return None
        if version != "v1":
            raise SmarterPluginError(f"Invalid version: {version}")
        retval = super().to_json(version=version)
        if not isinstance(retval, dict) or not self.plugin_data:
            raise SmarterPluginError(
                f"{self.formatted_class_name}.to_json() error: {self.name} plugin data is not a valid JSON object."
            )
        spec = retval[SAMKeys.SPEC.value]
        spec.pop(SAMPluginSpecKeys.DATA.value, None)
        spec[self.data_key] = self.plugin_data.manifest_data()
        return json.loads(json.dumps(retval))
