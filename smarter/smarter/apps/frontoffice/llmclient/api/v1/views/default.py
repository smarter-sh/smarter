# pylint: disable=W0611
"""The view of the prompt API that the urls of an LLMClient use, on the platform's API and on its own hosts."""

import traceback

from smarter.apps.backoffice.prompt.contract.builders import PromptChatApiInternalError
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .base import LLMClientApiBaseViewSet

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])


class DefaultLLMClientApiView(LLMClientApiBaseViewSet):
    """
    The prompt API: :class:`~.base.LLMClientApiBaseViewSet`, with the url's parameters and its error handling.

    It serves ``/prompt/`` on the hosts of deployed LLMClients (:mod:`smarter.urls.llmclients`), on their custom domains
    (:mod:`smarter.urls.console`), and under ``/api/v1/llm-clients/<id>/``
    (:mod:`smarter.apps.frontoffice.llmclient.api.v1.urls`).
    """

    def dispatch(self, request, *args, **kwargs):
        """
        Read the LLMClient's id or name from the url, handle the request, and convert an exception to an error response.

        .. code-block:: json

            {
                "session_key": "dde3dde5e3b97134f5bce5edf26ec05134da71d8485a86dfc9231149aaf0b0af",
                "messages": [
                    {
                        "role": "user",
                        "content": "Hello, World!"
                    }
                ]
            }

        :param request: The request, whose body is like the example.
        :param args: The url's positional arguments.
        :param kwargs: The url's keyword arguments: ``hashed_id``, ``llmclient_id`` or ``name``, or none of them for an
            LLMClient's own host.
        :returns: The superclass's response, or a ``500`` JSON response with a fixed message if it raised an exception.
            The exception is logged with its stack trace.
        """
        hashed_id = kwargs.pop("hashed_id", None)
        if hashed_id:
            self._llmclient_id = LLMClient.id_from_hashed_id(hashed_id)
        else:
            self._llmclient_id = kwargs.pop("llmclient_id", None)
        self._name = kwargs.pop("name", None)
        user_profile_id = self.user_profile.pk if self.user_profile else None
        logger.info("%s for user profile %s", self.llmclient, user_profile_id)

        try:
            retval = super().dispatch(request, *args, **kwargs)
        # pylint: disable=broad-except
        except Exception as e:
            # logged, never returned: the client receives the error envelope, without a stack trace.
            logger.error("DefaultLLMClientApiView.dispatch: %s, %s", e, traceback.format_exc())
            retval = self.error_response(
                request, PromptChatApiInternalError("An error occurred while processing your request.")
            )
        return retval
