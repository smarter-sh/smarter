# pylint: disable=W0613
"""Smarter API command-line interface 'prompt' config view."""

from typing import TYPE_CHECKING, Optional

from cache_results import lazy_cache as cache
from django.views.decorators.csrf import csrf_exempt

from smarter.apps.backoffice.prompt.const import SMARTER_CHAT_SESSION_KEY_NAME
from smarter.apps.backoffice.prompt.views.detailviews import PromptConfigView
from smarter.apps.core.journal.enum import SmarterJournalApiResponseKeys
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from ..base import APIV1CLIViewError
from .prompt import CACHE_EXPIRATION, ApiV1CliPromptBaseApiView

if TYPE_CHECKING:
    from django.http import HttpRequest


logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.API_LOGGING])


class ApiV1CliPromptConfigApiView(ApiV1CliPromptBaseApiView):
    """
    Smarter API command-line interface 'prompt' config view.

    Returns
    the configuration dict used to configure the React prompt component.

    This is a passthrough view that generates its response via PromptConfigView.
    PromptConfigView.post() is called with an optional session_key added to the
    json request body. If the session_key is provided then it is used to
    generate the response. If the session_key is not provided then PromptConfigView
    will generate a new session_key and return it in the response.

    In either case, the session_key that is returned will be cached for 24 hours
    using the cache_key property. Note that reused session_keys will be recached
    indefinitely.

    The cache_key is a combination of the class name, the prompt name and a client
    UID created from the machine mac address and its hostname.

    See docs.smarter.sh's example chat configuration for an example response to
    this request.
    """

    @property
    def formatted_class_name(self) -> str:
        """Returns the class name in a formatted string along with the name of this mixin."""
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
            "called for prompt %s with %s, args %s, kwargs %s",
            name,
            request.GET,
            args,
            kwargs,
        )

        uid: Optional[str] = self.uid
        session_key = kwargs.get(SMARTER_CHAT_SESSION_KEY_NAME)
        logger.debug(
            "view for prompt %s and client %s and session_key %s request user %s self.user %s account %s",
            name,
            uid,
            session_key,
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
