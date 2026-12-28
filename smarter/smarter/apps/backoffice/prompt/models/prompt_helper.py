# pylint: disable=C0115
"""
:class:`PromptHelper`, which finds or creates the chat session of a request.

The LLMClient's prompt api and the chat's configuration both use it, so they agree on which session a request belongs
to. The module also has the serializers of :attr:`PromptHelper.history`.
"""

from functools import cached_property
from typing import Optional, Union

from django.db import models
from django.db.utils import IntegrityError
from django.http import HttpRequest
from rest_framework import serializers
from smarter_types.messages import SmarterThreadMessage

from smarter.apps.backoffice.prompt.thread import load_thread
from smarter.apps.core.account.mixins.request import SmarterRequestMixin
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
    get_cached_llmclient_by_request,
)
from smarter.common.exceptions import SmarterConfigurationError, SmarterValueError
from smarter.common.utils import mask_identifier
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .prompt import Prompt, get_cached_prompt_by_session_key
from .prompt_plugin_usage import PromptPluginUsage
from .prompt_tool_call import PromptToolCall

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


# --------------------------------------------------------------------------------
# Mini Serializers - only used by PromptHelper.
# --------------------------------------------------------------------------------
class PromptSerializer(serializers.ModelSerializer):
    """
    Serializer for the Prompt model, with all of its fields but ``visitor`` and ``is_permanent``.

    The prompt history and the journal name chat sessions, never the visitors whom they profile: see
    :mod:`smarter.apps.backoffice.visitor.visitors`. ``is_permanent`` only concerns the history's purge.
    """

    class Meta:
        model = Prompt
        exclude = ["visitor", "is_permanent"]


class PromptToolCallSerializer(serializers.ModelSerializer):
    """Serializer of a :class:`PromptToolCall`, with its session, for :attr:`PromptHelper.history`."""

    prompt = PromptSerializer(read_only=True)

    class Meta:
        model = PromptToolCall
        fields = "__all__"


class PromptPluginUsageSerializer(serializers.ModelSerializer):
    """Serializer of a :class:`PromptPluginUsage`, with its session, for :attr:`PromptHelper.history`."""

    prompt = PromptSerializer(read_only=True)

    class Meta:
        model = PromptPluginUsage
        fields = "__all__"


class PromptHelper(SmarterRequestMixin):
    """
    The chat session of a request: its :class:`Prompt`, its LLMClient and its history.

    Creating a helper finds the session, or starts a new one, by these rules (see :meth:`existing_session`):

    - A session belongs to one LLMClient. The key of another LLMClient's session starts a new session.
    - A session belongs to one user, or to nobody, from its start. Another user's key doesn't open it.
    - With ``resume``, a user without a session of the key continues their latest one, e.g. on another device.

    :attr:`session_key` is therefore not always the key that the caller passed: read it from the helper afterwards. The
    owner of the session is the LLMClient's, not the user who sent the request.

    .. code-block:: python

        helper = PromptHelper(request, session_key, llmclient=llmclient)
        if helper.ready:
            thread = helper.prompt_history

    :param request: The request. None raises.
    :param session_key: The session key that the client sent, or None.
    :param llmclient: The LLMClient. If None, it is found from the request's url.
    """

    _chat: Optional[Prompt] = None
    _llmclient: Optional[LLMClient] = None
    _prompt_tool_call: Optional[Union[models.QuerySet, list]] = None
    _prompt_plugin_usage: Optional[Union[models.QuerySet, list]] = None
    _history: Optional[SmarterDictType] = None

    def __init__(
        self,
        request: Optional[HttpRequest],
        session_key: Optional[str],
        *args,
        llmclient: Optional[LLMClient] = None,
        end_user: str = "",
        resume: bool = False,
        **kwargs,
    ) -> None:
        """
        Find the request's chat session, or start a new one.

        :param request: The request.
        :param session_key: The session key that the client sent, or None.
        :param args: Unused.
        :param llmclient: The LLMClient, whose owner becomes the helper's user profile, account and user. If None, the
            LLMClient is found from the request's url.
        :param end_user: The hash of the user whose session it is, :attr:`Prompt.end_user`, or empty for an anonymous
            session.
        :param resume: Whether a user without a session of this key continues their latest one, e.g. on another device,
            instead of starting a new one.
        :param kwargs: Keyword arguments of :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin`.
        :raises SmarterValueError: If there is no request, or neither a session key nor an LLMClient.
        :raises SmarterConfigurationError: If a new session cannot be created.
        """
        if not request:
            raise SmarterValueError(f"{self.formatted_class_name} request object is required.")
        super().__init__(request, session_key=session_key, **kwargs)
        self._chat = None
        self._llmclient = llmclient
        self.end_user = end_user
        self.resume = resume
        self._prompt_tool_call = None
        self._prompt_plugin_usage = None
        self._history = None

        if not session_key and not llmclient:
            raise SmarterValueError(
                f"{self.formatted_class_name} either a session_key or a LLMClient instance is required"
            )

        if llmclient and llmclient.user_profile:
            self._user_profile = llmclient.user_profile
            self._account = llmclient.user_profile.account
            self._user = llmclient.user_profile.user

            # rerun the ready status check to ensure that the account is authorized and ready.
            self._am_ready = False
            # pylint: disable=W0104
            self.am_ready

        if session_key:
            self._session_key = session_key
        if self.session_key:
            self._chat = self.get_cached_chat()

    def __str__(self) -> str:
        """
        Return the session's key, unmasked.

        It is a credential, so a helper never belongs in a log entry.

        :returns: The session key.
        """
        return self.session_key

    @property
    def ready(self) -> bool:
        """
        Return whether the helper has everything that a prompt needs.

        :returns: True if the request is ready, and there is a session key, a Prompt and an LLMClient.
        """
        return bool(super().ready) and bool(self._session_key) and bool(self._chat) and bool(self._llmclient)

    def to_json(self) -> SmarterDictType:
        """
        Return the helper's state as a dictionary.

        It includes the session key and the whole conversation, so it does not belong in a log entry.

        :returns: The request's state, and the session, its LLMClient's id and its :attr:`history`, sorted by key.
        """
        return self.sorted_dict(
            {
                **super().to_json(),
                "ready": self.ready,
                "session_key": self.session_key,
                "prompt": self.prompt.id if self.prompt else None,  # type: ignore[return]
                "llmclient": self.llmclient.id if self.llmclient else None,  # type: ignore[return]
                "history": self.history,
                "unique_client_string": self.unique_client_string,
            }
        )

    @cached_property
    def formatted_class_name(self) -> str:
        """
        Return the helper's name and id, formatted for messages.

        :returns: The name, e.g. ``smarter.apps.backoffice.prompt.models.prompt_helper.PromptHelper[4381]``.
        """
        class_name = f"{__name__}.{PromptHelper.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    @property
    def prompt(self):
        """
        Return the request's chat session.

        :returns: The Prompt, or None if there is no session key.
        """
        return self._chat

    @property
    def llmclient(self):
        """
        Return the LLMClient of the session.

        :returns: The LLMClient that the helper was created with, or the one that the request's url names, e.g. ``hr``
            for ``https://hr.3141-5926-5359.alpha.api.example.com/``. None if there is neither.
        """
        if self._llmclient:
            return self._llmclient
        request = self.smarter_request
        if request is None:
            return None
        self._llmclient = get_cached_llmclient_by_request(request=request)
        return self._llmclient

    @property
    def prompt_history(self) -> list[SmarterThreadMessage]:
        """
        Return the session's thread: its messages, in order.

        See :func:`smarter.apps.backoffice.prompt.thread.load_thread`.

        :returns: The messages. The list is empty for a new session, or without one.
        """
        if self.prompt is None:
            return []
        thread = load_thread(self.prompt.pk)
        return thread

    @property
    def prompt_tool_call(self) -> Union[models.QuerySet, list]:
        """
        Return the session's tool calls, newest first.

        :returns: The tool calls. They are read once, and then kept.
        """
        # "is not None": an empty result is cached too, rather than queried again on every access.
        if self._prompt_tool_call is not None:
            return self._prompt_tool_call
        self._prompt_tool_call = PromptToolCall.objects.filter(prompt=self.prompt).order_by("-created_at") or []
        return self._prompt_tool_call

    @property
    def prompt_plugin_usage(self) -> Union[models.QuerySet, list]:
        """
        Return the session's uses of plugins, newest first.

        :returns: The uses. They are read once, and then kept.
        """
        if self._prompt_plugin_usage is not None:
            return self._prompt_plugin_usage
        self._prompt_plugin_usage = PromptPluginUsage.objects.filter(prompt=self.prompt).order_by("-created_at") or []
        return self._prompt_plugin_usage

    @property
    def history(self) -> SmarterDictType:
        """
        Return the session and everything recorded about it, serialized.

        The conversation's text is in it, so it does not belong in a log entry.

        :returns: A dictionary with the keys ``prompt``, ``prompt_history``, ``prompt_tool_call_history``,
            ``prompt_plugin_usage_history`` and ``llmclient_request_history``. The last is None, for the caller to set.
        """
        if self._history is not None:
            return self._history
        chat_serializer = PromptSerializer(self.prompt)
        prompt_tool_call_serializer = PromptToolCallSerializer(self.prompt_tool_call, many=True)
        prompt_plugin_usage_serializer = PromptPluginUsageSerializer(self.prompt_plugin_usage, many=True)
        self._history = {
            "prompt": chat_serializer.data,
            "prompt_history": self.prompt_history,
            "prompt_tool_call_history": prompt_tool_call_serializer.data,
            "prompt_plugin_usage_history": prompt_plugin_usage_serializer.data,
            # these two will be added upstream.
            "llmclient_request_history": None,  # LLMClientRequests
        }
        return self._history

    def latest_session(self) -> Optional[Prompt]:
        """
        Return the user's latest chat session with the LLMClient, whatever device they started it on.

        :returns: The session, or None for an anonymous user, or a user's first chat.
        """
        if not self.end_user or not self.llmclient:
            return None
        sessions = Prompt.objects.filter(llmclient=self.llmclient, end_user=self.end_user)
        return sessions.select_related("llmclient").order_by("-created_at").first()

    def existing_session(self) -> Optional[Prompt]:
        """
        Return the chat session that the request continues.

        That is the session key's, if it is this LLMClient's and this user's. Otherwise the helper gets a new session
        key, or, with ``resume``, the user's latest session.

        :returns: The session, or None to start a new one, with :attr:`session_key`.
        """
        prompt: Optional[Prompt] = None
        if self.session_key:
            try:
                prompt = get_cached_prompt_by_session_key(self.session_key)
            except Prompt.DoesNotExist:
                pass

        if prompt and self.llmclient and prompt.llmclient_id != self.llmclient.id:  # type: ignore[attr-defined]
            # A session belongs to one llmclient. A key of another llmclient's session, e.g. a
            # session_key cookie that the browser sends to every host of the platform's domain,
            # starts a new session rather than continuing the other llmclient's chat.
            # The key is masked: it is a credential for the other llmclient's chat.
            masked_session_key = mask_identifier(self.session_key)
            logger.warning(
                "session_key %s belongs to llmclient %s, not %s. Starting a new session.",
                masked_session_key,
                prompt.llmclient_id,  # type: ignore[attr-defined]
                self.llmclient.id,  # type: ignore[attr-defined]
            )
            prompt = None
            self._session_key = self.generate_session_key()

        if prompt and prompt.end_user != self.end_user:
            # A session is one user's, or anonymous, from its start to its end. The key of another user's session,
            # or of an anonymous one, e.g. the cookie from before the user signed in, doesn't open it.
            masked_session_key = mask_identifier(self.session_key)
            logger.info("session_key %s belongs to another user, or to nobody. Not opening it.", masked_session_key)
            prompt = None
            self._session_key = self.generate_session_key()

        if not prompt and self.resume:
            prompt = self.latest_session()
            if prompt:
                self._session_key = prompt.session_key

        return prompt

    def get_cached_chat(self) -> Optional[Prompt]:
        """
        Return the session that the request continues, or create a new one.

        :returns: The Prompt, or None without a request.
        :raises SmarterValueError: If a new session has no LLMClient.
        :raises SmarterConfigurationError: If a new session cannot be created.
        :raises ValueError: If the session has no LLMClient.
        """
        if not self.smarter_request:
            logger.error("request object is required for PromptHelper.")
            return None

        prompt = self.existing_session()
        if not prompt:
            prompt = self._create_prompt()

        if not prompt.llmclient:
            raise ValueError(f"{self.formatted_class_name} LLMClient instance is required for Prompt object.")

        return prompt

    def _create_prompt(self) -> Prompt:
        """
        Create the Prompt of a new session.

        :returns: The new Prompt.
        :raises SmarterValueError: If there is no LLMClient.
        :raises SmarterConfigurationError: If there is no user profile or IP address, or the database refuses the row.
        """
        if not self.llmclient:
            raise SmarterValueError(
                f"{self.formatted_class_name} LLMClient instance is required for creating a Prompt object."
            )
        # both columns are NOT NULL, so the database would refuse the row with an IntegrityError.
        if self.user_profile is None:
            raise SmarterConfigurationError(
                f"{self.formatted_class_name} user_profile is required for creating a Prompt object."
            )
        if self.ip_address is None:
            raise SmarterConfigurationError(
                f"{self.formatted_class_name} ip_address is required for creating a Prompt object."
            )

        try:
            # modify the unit test server URL
            # to a more Django friendly URL.
            django_friendly_url = self.url or ""
            django_friendly_url = django_friendly_url.replace("http://testserver/", "http://testserver.local/")
            # The User-Agent header has no length limit, but its column does: a longer value
            # would make the database raise DataError, and the request fail with a 500.

            # pylint: disable=W0212
            user_agent_field = Prompt._meta.get_field("user_agent")
            user_agent_max_length = None
            if isinstance(user_agent_field, models.CharField):
                user_agent_max_length = user_agent_field.max_length
            user_agent = self.user_agent
            if not user_agent:
                user_agent = "user_agent"
            user_agent = user_agent[:user_agent_max_length]
            # annotated, so that type checkers without the Django plugin (Pylance) know it's not None.
            new_prompt: Prompt = Prompt.objects.create(
                session_key=self.session_key,
                user_profile=self.user_profile,
                llmclient=self.llmclient,
                ip_address=self.ip_address,
                user_agent=user_agent,
                url=django_friendly_url,
                end_user=self.end_user,
            )
        except IntegrityError as e:
            raise SmarterConfigurationError(f"{self.formatted_class_name} - IntegrityError: {str(e)}") from e
        return new_prompt
