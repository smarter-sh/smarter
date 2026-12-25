"""
The link that opens a FileLibraryPlugin's file: ``/files/<token>/`` (ADR-040).

A FileLibraryPlugin gives the LLM, for each file that it shows, a link to Smarter rather than to the file. Opening the
link checks it and records the open in the link's chat session. Then it either redirects the browser to a url that S3,
the operator's CloudFront distribution, or a cloud drive that redirects (e.g. Dropbox) signs for a few minutes, or, for
a cloud drive that streams (e.g. OneDrive and Google Drive), streams the file's bytes from the drive itself, up to
:data:`~smarter.apps.backoffice.llmtool.plugin.file.drives.streaming.MAX_STREAMED_FILE_BYTES`. So a
copied link stops working when its chat session is deleted, and every open is recorded on the server, whatever page or
chat the link was clicked in.

The link is public, like the chat that shows it: its signature is what allows it. The url to which it redirects is a
credential for a few minutes, so it is never logged. A streamed file comes from Smarter's own domain, so it is shown in
the browser only when its type can't run a script (see
:meth:`~smarter.apps.backoffice.llmtool.plugin.file.drives.base.CloudDrive.content_disposition_type`), and is otherwise
saved, with a sandbox that keeps it from running one anyway.
"""

from django.core import signing
from django.http import (
    Http404,
    HttpRequest,
    HttpResponse,
    HttpResponseRedirect,
    StreamingHttpResponse,
)
from django.http.response import HttpResponseBase
from django.utils.http import content_disposition_header
from django.views import View
from smarter_types import SAMPluginClasses

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.llmtool.plugin.file.drives import (
    CloudDrive,
    SmarterCloudDriveError,
    SmarterCloudDriveFileTooLargeError,
)
from smarter.apps.backoffice.llmtool.plugin.file.file_library import (
    FileLibraryPlugin,
    FileLink,
    SmarterFileLibraryPluginError,
)
from smarter.apps.backoffice.prompt.models import FileEvent, Prompt
from smarter.apps.backoffice.storage.exceptions import AppStorageRefusedError
from smarter.apps.core.infrastructure.exceptions import (
    InfrastructureNotReadyError,
    RemoteStorageServiceError,
    StorageServiceError,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])

UNAVAILABLE = "This file is not available right now."
"""The answer when the storage can't make a url, or the drive can't send the file."""

OPEN_ERRORS = (
    AppStorageRefusedError,
    StorageServiceError,
    RemoteStorageServiceError,
    InfrastructureNotReadyError,
    SmarterFileLibraryPluginError,
    SmarterCloudDriveError,
)
"""The errors of a storage or a drive that can't open a file, which answer 502."""

SANDBOX_EXEMPT_CONTENT_TYPES = ("application/pdf",)
"""Content types that the browser's own viewer shows, which a sandbox would block."""


class FileLibraryFileView(View):
    """
    Open one file of a FileLibraryPlugin, through a signed link.

    Answers 404 for a link that isn't Smarter's, is too old, names a deleted plugin or chat session, names a file
    that the plugin's filters no longer permit, or names no file of the plugin's drive; 413 for a streamed file that
    is too large; and 502 when the storage can't make a url, or the drive can't send the file.
    """

    def get(self, request: HttpRequest, token: str) -> HttpResponseBase:
        """
        Record the open, then redirect to the file, or stream it.

        :param request: The request.
        :param token: The link's signed token.
        :returns: A redirect to the file, which the browser follows at once, or the file itself.
        :raises Http404: If the link isn't valid any more.
        """
        link = self.link_of(token)
        plugin_meta, plugin = self.plugin_of(link)
        plugin_data = plugin.plugin_data
        if plugin_data is not None and plugin_data.streams_files:
            return self.stream(plugin_meta, plugin, link)
        return self.redirect(plugin_meta, plugin, link)

    @staticmethod
    def link_of(token: str) -> FileLink:
        """
        Read the link's token.

        :param token: The token.
        :returns: The link.
        :raises Http404: If the token isn't Smarter's, or is too old.
        """
        try:
            link = FileLink.from_token(token)
        except signing.BadSignature as e:
            logger.info("refused a file link: %s", e)
            raise Http404("This link has expired.") from e
        return link

    @staticmethod
    def plugin_of(link: FileLink) -> tuple[PluginMeta, FileLibraryPlugin]:
        """
        Return the link's plugin, which must still permit its file, and whose chat session must still exist.

        :param link: The link.
        :returns: The plugin's meta and the plugin.
        :raises Http404: If the plugin or the chat session was deleted, or the plugin no longer permits the file.
        """
        file_library_class = SAMPluginClasses.FILE_LIBRARY.value
        plugin_meta = PluginMeta.objects.filter(id=link.plugin_id, plugin_class=file_library_class).first()
        if plugin_meta is None:
            raise Http404("This file is no longer available.")
        plugin = FileLibraryPlugin(plugin_meta=plugin_meta, user_profile=plugin_meta.user_profile)
        plugin_data = plugin.plugin_data
        if plugin_data is None or not plugin_data.permits(link.key, link.content_type):
            raise Http404("This file is no longer available.")
        if plugin_data.uses_drive and not link.file_id:
            raise Http404("This file is no longer available.")
        if link.chat_session_id is not None:
            session_exists = Prompt.objects.filter(id=link.chat_session_id).exists()
            if not session_exists:
                raise Http404("This link has expired.")
        return plugin_meta, plugin

    @staticmethod
    def record_open(plugin_meta: PluginMeta, link: FileLink) -> None:
        """
        Record the open in the link's chat session, if it has one.

        :param plugin_meta: The plugin's meta.
        :param link: The link.
        """
        if link.chat_session_id is not None:
            FileEvent.objects.create(
                prompt_id=link.chat_session_id,
                plugin=plugin_meta,
                key=link.key,
                event=FileEvent.Events.OPENED,
            )
        logger.info("opened a file of plugin %s", plugin_meta.name)

    def redirect(self, plugin_meta: PluginMeta, plugin: FileLibraryPlugin, link: FileLink) -> HttpResponse:
        """
        Record the open, then redirect to a url that downloads the file for a few minutes.

        :param plugin_meta: The plugin's meta.
        :param plugin: The plugin.
        :param link: The link.
        :returns: The redirect, or a 502 if the url can't be made.
        """
        try:
            url = plugin.download_url(link.key, link.file_id)
        except OPEN_ERRORS as e:
            logger.warning("could not open a file of plugin %s: %s", plugin_meta.name, e)
            return HttpResponse(UNAVAILABLE, status=502, content_type="text/plain")
        self.record_open(plugin_meta, link)
        response = HttpResponseRedirect(url)
        # the url is a credential for a few minutes: no cache keeps the redirect, and no referrer carries it.
        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"
        return response

    def stream(self, plugin_meta: PluginMeta, plugin: FileLibraryPlugin, link: FileLink) -> HttpResponseBase:
        """
        Record the open, then stream the file from its drive.

        :param plugin_meta: The plugin's meta.
        :param plugin: The plugin.
        :param link: The link.
        :returns: The file, a 413 if it is too large, or a 502 if the drive can't send it.
        """
        try:
            streamed = plugin.stream_file(link.file_id)
        except SmarterCloudDriveFileTooLargeError as e:
            logger.warning("did not open a file of plugin %s: %s", plugin_meta.name, e)
            return HttpResponse(str(e), status=413, content_type="text/plain")
        except OPEN_ERRORS as e:
            logger.warning("could not open a file of plugin %s: %s", plugin_meta.name, e)
            return HttpResponse(UNAVAILABLE, status=502, content_type="text/plain")
        self.record_open(plugin_meta, link)
        content_type = streamed.content_type
        disposition = CloudDrive.content_disposition_type(content_type)
        as_attachment = disposition == "attachment"
        response = StreamingHttpResponse(streamed.chunks(), content_type=content_type)
        disposition_header = content_disposition_header(as_attachment, streamed.name)
        if disposition_header:
            response["Content-Disposition"] = disposition_header
        if streamed.size is not None:
            response["Content-Length"] = str(streamed.size)
        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"
        response["X-Content-Type-Options"] = "nosniff"
        if content_type not in SANDBOX_EXEMPT_CONTENT_TYPES:
            # a sandbox without allow-scripts keeps the file from running a script on Smarter's domain.
            response["Content-Security-Policy"] = "sandbox"
        return response


__all__ = ["FileLibraryFileView"]
