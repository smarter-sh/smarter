# pylint: disable=W0613
"""
The cli api's ``prompt/config`` command: return the configuration of a chat with an LLMClient.

Its path is ``/api/v1/cli/prompt/config/<name>/``, and ``smarter chat config`` calls it. The configuration is what
Smarter Chat needs to show the LLMClient: its settings, its session key, and the conversation so far.
"""

from typing import TYPE_CHECKING, Optional

from cache_results import lazy_cache as cache
from django.views.decorators.csrf import csrf_exempt

from smarter.apps.backoffice.prompt.views.detailviews import PromptConfigView
from smarter.apps.core.journal.enum import SmarterJournalApiResponseKeys
from smarter.common.const import SMARTER_CHAT_SESSION_KEY_NAME
from smarter.common.utils import mask_identifier
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from ..base import APIV1CLIViewError
from .prompt import CACHE_EXPIRATION, ApiV1CliPromptBaseApiView

if TYPE_CHECKING:
    from django.http import HttpRequest


logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.API_LOGGING])


class ApiV1CliPromptConfigApiView(ApiV1CliPromptBaseApiView):
    """
    Return an LLMClient's prompt configuration, and remember its session key.

    The response is that of :class:`~smarter.apps.backoffice.prompt.views.detailviews.PromptConfigView`, which starts a
    conversation if the request has no session key. The key is cached for 24 hours, for the user, the LLMClient and the
    computer (``uid``), so that a ``prompt`` command that follows continues the same conversation. The documentation has
    an example of the response, in ``docs/source/smarter-resources/prompt/``.
    """

    @property
    def formatted_class_name(self) -> str:
        """Return the view's class name, as log and error messages show it."""
        inherited_class = super().formatted_class_name
        return f"{inherited_class}.{ApiV1CliPromptConfigApiView.__name__}[{id(self)}]"

    @csrf_exempt
    def post(self, request: "HttpRequest", name: str, *args, **kwargs):
        """
        Return the LLMClient's prompt config, and cache its chat session key for the cli client.

        :param request: The cli's request.
        :param name: The LLMClient's name.
        :returns: The prompt config view's response.
        :raises APIV1CLIViewError: when the response is not a JSON object whose ``data`` is an object.
        """
        logger.debug(
            "called for prompt %s with the parameters %s",
            name,
            sorted(request.GET),
        )

        uid: Optional[str] = self.uid
        session_key = kwargs.get(SMARTER_CHAT_SESSION_KEY_NAME)
        logger.debug(
            "view for prompt %s and client %s and session_key %s request user %s self.user %s account %s",
            name,
            mask_identifier(uid),
            mask_identifier(session_key),
            request.user,
            self.user,
            self.account,
        )

        response = PromptConfigView.as_view(legacy_keys=False, include_diagnostics=True)(
            request, *args, name=name, uid=uid, session_key=session_key, user_profile=self.user_profile, **kwargs
        )

        try:
            content = json.loads(response.content.decode("utf-8"))  # type: ignore[union-attr]
            if not isinstance(content, dict):
                raise APIV1CLIViewError(
                    f"Misconfigured. Expected a JSON object in response content for prompt config view but received {type(content).__name__}."
                )
            content = content.get(SmarterJournalApiResponseKeys.DATA)
            if not isinstance(content, dict):
                raise APIV1CLIViewError(
                    f"Misconfigured. Expected a JSON object in response data for prompt config view but received {type(content).__name__}."
                )
            session_key = content.get(SMARTER_CHAT_SESSION_KEY_NAME)
            cache.set(key=self.required_cache_key, value=session_key, timeout=CACHE_EXPIRATION)
            logger.debug(
                "cached session key for prompt config view with key %s",
                self.cache_key,
            )
        except json.JSONDecodeError as e:
            raise APIV1CLIViewError("Misconfigured. Failed to cache session key for prompt config view.") from e

        logger.debug("completed for prompt config view: %s", response)
        return response
