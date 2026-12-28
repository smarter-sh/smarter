# pylint: disable=W0613,C0302
"""
The Prompt Engineer's Workbench's page, :class:`PromptWorkbenchView`, and the chat's prompt session.

:class:`SmarterPromptSession` is the chat session of a request, which the chat's configuration api,
:class:`~smarter.apps.backoffice.prompt.views.detailviews.prompt_config_view.PromptConfigView`, creates or resumes.
"""

from typing import Optional

from django.http import (
    HttpRequest,
)

from smarter.apps.backoffice.prompt.models import Prompt, PromptHelper
from smarter.apps.backoffice.prompt.signals import prompt_session_invoked
from smarter.apps.core.platform.console.app import ConsoleAppView
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
)
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import (
    SmarterException,
)
from smarter.common.helpers.url_helpers import clean_url
from smarter.common.mixins import SmarterHelperMixin
from smarter.lib import logging
from smarter.lib.django import waffle

MAX_RETURNED_PLUGINS = 10
"""An unused limit.

The configuration api has its own.
"""

PROMPT_LIST_CACHE_TIMEOUT = smarter_settings.subsystem_cache_expiration
"""An unused cache lifetime, in seconds."""

WORKBENCH_CACHE_TIMEOUT = 10  # 10 seconds. keeps the workbench snappy while avoiding appearing stale.
"""An unused cache lifetime, in seconds."""


def should_log(level):
    """
    Return whether the module's DEBUG and INFO messages are logged.

    :param level: The message's level, which is ignored.
    :returns: True if the ``PROMPT_LOGGING`` waffle switch is on.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PROMPT_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


def should_log_verbose(level):
    """
    Return whether the module's verbose messages are logged.

    :param level: The message's level, which is ignored.
    :returns: True if ``smarter_settings.verbose_logging`` is on.
    """
    return smarter_settings.verbose_logging


verbose_logger = logging.getSmarterLogger(__name__, condition_func=should_log_verbose)


class SmarterChatappViewError(SmarterException):
    """The base class of the errors of the chat's views."""

    @property
    def get_formatted_err_message(self):
        """
        Return the start of the errors' messages.

        :returns: The text.
        """
        return "Smarter Chatapp error"


class SmarterPromptSession(SmarterHelperMixin):
    """
    The chat session of a request, which a :class:`~smarter.apps.backoffice.prompt.models.PromptHelper` finds or starts.

    :attr:`session_key` may differ from the key that the request sent, because the key of another LLMClient's session,
    or of another user's, starts a new session. Two sessions are equal when they have the same key.

    Creating a session sends the ``prompt_session_invoked`` signal.

    :param request: The request.
    :param session_key: The session key that the client sent.
    :param llmclient: The LLMClient.
    """

    _chat: Optional[Prompt] = None
    _chat_helper: Optional[PromptHelper] = None
    _llmclient: Optional[LLMClient] = None
    request: Optional[HttpRequest] = None
    """The request that the session was created for."""

    _session_key: str

    @property
    def formatted_class_name(self) -> str:
        """
        Return the view's name and id, formatted for messages.

        :returns: The name, with the module's path.
        """
        class_name = f"{__name__}.{SmarterPromptSession.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    def __init__(self, request: HttpRequest, session_key: str, *args, llmclient: Optional[LLMClient] = None, **kwargs):
        """
        Find the request's chat session, or start a new one.

        :param request: The request.
        :param session_key: The session key that the client sent. A value that isn't a string is logged as an error.
        :param args: Positional arguments of :class:`~smarter.apps.backoffice.prompt.models.PromptHelper`.
        :param llmclient: The LLMClient.
        :param kwargs: Keyword arguments of the same class, e.g. ``end_user`` and ``resume``.
        :raises SmarterValueError: If there is neither a session key nor an LLMClient.
        """
        super().__init__()
        verbose_logger.debug("called with session_key=%s, llmclient=%s", session_key, llmclient)
        self.request = request
        if not isinstance(session_key, str):
            logger.error(
                "session_key is not a string: %s",
                type(session_key),
            )
        self._session_key = session_key

        if llmclient:
            self._llmclient = llmclient
            self.user_profile = llmclient.user_profile

        # leaving this in place as a reminder that we need one or the other
        if not self.session_key and not self.llmclient:
            logger.error(
                "either session_key or llmclient must be provided",
            )

        self._chat_helper = PromptHelper(request, self.session_key, *args, llmclient=self.llmclient, **kwargs)
        self._chat = self._chat_helper.prompt
        # PromptHelper starts a new session when the key belongs to another llmclient's session.
        self._session_key = self._chat_helper.session_key

        prompt_session_invoked.send(sender=self.__class__, instance=self, request=request)

    def __str__(self) -> str:
        """
        Return the session's class, LLMClient and session key.

        The key is a credential, and it isn't masked here. The log's
        :class:`~smarter.lib.logging.formatters.SmarterFormatter` masks it in every log entry.

        :returns: The text.
        """
        return f"{self.__class__.__name__}[{id(self)}](llmclient={self.llmclient}, session_key={self.session_key})"

    def __repr__(self) -> str:
        """
        Return the same text as :meth:`__str__`.

        :returns: The text.
        """
        return self.__str__()

    def __hash__(self) -> int:
        """
        Return the hash of the session key, consistent with :meth:`__eq__`.

        :returns: The hash.
        """
        return hash(self.session_key)

    def __eq__(self, other: object) -> bool:
        """
        Return whether two sessions have the same session key.

        :param other: The object to compare to.
        :returns: True if the keys are equal, or ``NotImplemented`` for an object of another class.
        """
        if not isinstance(other, SmarterPromptSession):
            return NotImplemented
        return self.session_key == other.session_key

    @property
    def session_key(self) -> str:
        """
        Return the session's key, which the client sends with each prompt.

        :returns: The key.
        """
        if self._session_key is None:
            logger.error(
                "session_key is None. This should not happen. Please report this issue to the Smarter team.",
            )
        return self._session_key

    @property
    def llmclient(self):
        """
        Return the LLMClient that the session was created with.

        :returns: The LLMClient, or None.
        """
        return self._llmclient

    @property
    def prompt(self):
        """
        Return the session's Prompt.

        :returns: The Prompt, or None.
        """
        return self._chat

    @property
    def chat_helper(self):
        """
        Return the helper that found or started the session.

        :returns: The PromptHelper.
        """
        return self._chat_helper

    def clean_url(self, url: str) -> str:
        """
        Return a url without its query string, and without a ``/config/`` at its end.

        :param url: The url.
        :returns: The base url of the LLMClient.
        """
        retval = clean_url(url)
        if retval.endswith("/config/"):
            retval = retval[:-8]
        return retval


class PromptWorkbenchView(ConsoleAppView):
    """
    The page of an LLMClient's workbench, ``/workbench/llm-clients/<hashed_id>/prompt/``.

    It is the single-page console's page (ADR-035). The console renders ``@smarter/workbench``: the chat with the
    LLMClient, which is Smarter Chat (the ``@smarter.sh/ui-chat`` npm package), and the developer Console beside it.

    The chat reads its configuration from the public api, ``/api/v1/llm-clients/<hashed_id>/config/``
    (:class:`~smarter.apps.backoffice.prompt.views.detailviews.prompt_config_view.PromptConfigView`), and the Console's
    tabs call the web console's api, ``/api/web/prompt/llm-clients/<hashed_id>/``. The console first asks the resource
    api for the LLMClient, and shows Page not found to a user who may not read it. Django keeps this view at the path it
    served the page at, so that its url name, and ``LLMClient.workbench_url``, still reverse.
    """
