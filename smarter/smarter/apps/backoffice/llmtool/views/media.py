"""
The link to a file of a chat session: ``/chat-media/<token>.<extension>``.

The file is an image or a recording that the LLM made, or a file that the person attached
(:mod:`smarter.apps.backoffice.llmtool.attachments`).

A media tool (:mod:`smarter.apps.backoffice.llmtool.media`) saves each file privately in the platform's storage, and
gives the LLM this link to it, which the LLM writes into its reply. Opening the link redirects the browser to a url
that the storage signs for a few minutes. So the link in the conversation keeps working for as long as the
conversation exists, and stops when it is deleted. The extension ends the link so that the chat knows an image from a
recording, and shows the right player.

The link is public, like the chat that shows it: its token is what allows it, as a signed url's signature does. The
url to which it redirects is a credential for a few minutes, so it is never logged.
"""

from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.views import View

from smarter.apps.backoffice.prompt.models import PromptMedia
from smarter.apps.core.infrastructure.exceptions import (
    InfrastructureNotReadyError,
    StorageServiceError,
)
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])

URL_SECONDS = 300
"""How long the storage's url of a file works: long enough for the browser to download it, and no longer."""

UNAVAILABLE = "This file is not available right now."
"""The answer when the storage can't make a url."""


class PromptMediaView(View):
    """
    Open one image or recording that the LLM made, through its link.

    Answers 404 for a token that names no file, e.g. one whose chat session was deleted, or whose extension isn't the
    file's, and 502 when the storage can't make a url.
    """

    def get(self, request: HttpRequest, token: str, extension: str) -> HttpResponse:
        """
        Redirect to the file.

        :param request: The request.
        :param token: The file's token.
        :param extension: The file's extension, e.g. ``png``.
        :returns: A redirect to the file, which the browser follows at once, or a 502.
        :raises Http404: If the link names no file.
        """
        media = PromptMedia.objects.filter(token=token, extension=extension).first()
        if media is None or not media.object_key:
            raise Http404("This file is no longer available.")
        try:
            # with a file name, the browser saves the file. Without one, it shows the image or plays the recording.
            filename = media.name if media.kind == PromptMedia.Kinds.DOCUMENT else None
            url = infrastructure.storage.presigned_url(media.object_key, URL_SECONDS, filename)
        except (StorageServiceError, InfrastructureNotReadyError) as e:
            logger.warning("could not open media file %s: %s", media.pk, e)
            return HttpResponse(UNAVAILABLE, status=502, content_type="text/plain")
        response = HttpResponseRedirect(url)
        # the url is a credential for a few minutes: no cache keeps the redirect, and no referrer carries it.
        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"
        return response


__all__ = ["PromptMediaView"]
