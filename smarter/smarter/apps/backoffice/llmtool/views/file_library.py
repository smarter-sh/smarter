"""
The link that opens a FileLibraryPlugin's file: ``/files/<token>/`` (ADR-040).

A FileLibraryPlugin gives the LLM, for each file that it shows, a link to Smarter rather than to the file. Opening the
link checks it, records the open in the link's chat session, and redirects the browser to a url that S3, or the
operator's CloudFront distribution, signs for a few minutes. So a copied link stops working when its chat session is
deleted, and every open is recorded on the server, whatever page or chat the link was clicked in.

The link is public, like the chat that shows it: its signature is what allows it. The url to which it redirects is a
credential for a few minutes, so it is never logged.
"""

from django.core import signing
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.views import View
from smarter_types import SAMPluginClasses

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.llmtool.plugin.file_library import (
    FileLibraryPlugin,
    FileLink,
    SmarterFileLibraryPluginError,
)
from smarter.apps.backoffice.prompt.models import FileEvent, Prompt
from smarter.apps.core.infrastructure.exceptions import (
    InfrastructureNotReadyError,
    RemoteStorageServiceError,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


class FileLibraryFileView(View):
    """
    Open one file of a FileLibraryPlugin, through a signed link.

    Answers 404 for a link that isn't Smarter's, is too old, names a deleted plugin or chat session, or names a file
    that the plugin's filters no longer permit, and 502 when the storage can't make a url.
    """

    def get(self, request: HttpRequest, token: str) -> HttpResponse:
        """
        Record the open, then redirect to the file.

        :param request: The request.
        :param token: The link's signed token.
        :returns: A redirect to the file, which the browser follows at once.
        :raises Http404: If the link isn't valid any more.
        """
        try:
            link = FileLink.from_token(token)
        except signing.BadSignature as e:
            logger.info("refused a file link: %s", e)
            raise Http404("This link has expired.") from e

        file_library_class = SAMPluginClasses.FILE_LIBRARY.value
        plugin_meta = PluginMeta.objects.filter(id=link.plugin_id, plugin_class=file_library_class).first()
        if plugin_meta is None:
            raise Http404("This file is no longer available.")
        plugin = FileLibraryPlugin(plugin_meta=plugin_meta, user_profile=plugin_meta.user_profile)
        plugin_data = plugin.plugin_data
        if plugin_data is None or not plugin_data.permits(link.key):
            raise Http404("This file is no longer available.")

        if link.chat_session_id is not None:
            session_exists = Prompt.objects.filter(id=link.chat_session_id).exists()
            if not session_exists:
                raise Http404("This link has expired.")

        try:
            url = plugin.download_url(link.key)
        except (RemoteStorageServiceError, InfrastructureNotReadyError, SmarterFileLibraryPluginError) as e:
            logger.warning("could not open a file of plugin %s: %s", plugin_meta.name, e)
            return HttpResponse("This file is not available right now.", status=502, content_type="text/plain")

        if link.chat_session_id is not None:
            FileEvent.objects.create(
                prompt_id=link.chat_session_id,
                plugin=plugin_meta,
                key=link.key,
                event=FileEvent.Events.OPENED,
            )
        logger.info("opened a file of plugin %s", plugin_meta.name)

        response = HttpResponseRedirect(url)
        # the url is a credential for a few minutes: no cache keeps the redirect, and no referrer carries it.
        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"
        return response


__all__ = ["FileLibraryFileView"]
