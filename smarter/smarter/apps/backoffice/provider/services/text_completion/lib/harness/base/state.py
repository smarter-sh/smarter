"""
The harness's constructor, and everything that it holds while it runs one prompt.

A harness runs one prompt and is then thrown away, so its attributes are the prompt's state: the request and its
person, account and LLMClient, the Provider and its settings, the session's message thread, each request and response,
and the token counts that are charged. :class:`ProviderState` declares them all, in ``__slots__``, and its
``__init__`` sets them from the caller's arguments.

Every other mixin of :class:`~.SmarterHarnessBase` builds on this class and reads its attributes. It is the only one
that declares ``__slots__``, because Python can't combine two base classes that each declare slots of their own.
"""

from functools import cached_property
from typing import List, Optional

from openai.types.chat.chat_completion import ChatCompletion
from pydantic import SecretStr

from smarter.apps.backoffice.llmtool.plugin.base import PluginBase
from smarter.apps.backoffice.llmtool.toolkit import Toolkit
from smarter.apps.backoffice.prompt.signals import llm_provider_initialized
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
)
from smarter.common.conf import smarter_settings
from smarter.common.helpers.console_helpers import SmarterFormattedText
from smarter.lib.typing import SmarterDictType

from .prompt_run import PromptRunState


class ProviderState(PromptRunState):
    """
    A provider's constructor, and the attributes that it sets: its settings, the request, the thread and the responses.

    Every other part of :class:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.SmarterHarnessBase`
    extends this class, and only this one declares ``__slots__``: Python can't combine two classes
    that each declare slots of their own.
    """

    __slots__ = (
        "_default_model",
        "_default_system_role",
        "_default_temperature",
        "_default_max_completion_tokens",
        "_valid_chat_completion_models",
        "_messages",
        "_base_url",
        "_api_key",
        "data",
        "plugins",
        "functions",
        "model",
        "temperature",
        "reasoning_effort",
        "model_warnings",
        "max_completion_tokens",
        "input_text",
        "completion_tokens",
        "prompt_tokens",
        "total_tokens",
        "reference",
        "iteration",
        "request_meta_data",
        "first_iteration",
        "first_response",
        "second_iteration",
        "second_response",
        "serialized_tool_calls",
        "tools",
        "offered_toolkits",
        "offered_functions",
    )

    _default_model: Optional[str]
    _default_system_role: Optional[str]
    _default_temperature: Optional[float]
    _default_max_completion_tokens: Optional[int]

    _valid_chat_completion_models: Optional[list[str]]
    _messages: Optional[list[SmarterThreadMessage]]

    _base_url: Optional[str]
    _api_key: Optional[str]

    data: Optional[SmarterDictType]
    plugins: Optional[List[PluginBase]]
    functions: Optional[List[str]]

    model: Optional[str]
    temperature: Optional[float]
    reasoning_effort: Optional[str]
    model_warnings: set[str]
    max_completion_tokens: Optional[int]
    input_text: Optional[str]

    completion_tokens: Optional[int]
    prompt_tokens: Optional[int]
    total_tokens: Optional[int]
    reference: Optional[str]

    iteration: int
    request_meta_data: SmarterDictType
    first_iteration: SmarterDictType
    first_response: Optional[ChatCompletion]
    second_response: Optional[ChatCompletion]
    second_iteration: Optional[SmarterDictType]
    serialized_tool_calls: Optional[list[SmarterDictType]]

    # built-in tools that we make available to all providers
    tools: Optional[list[SmarterDictType]]
    offered_toolkits: dict[str, Toolkit]
    offered_functions: dict[str, Toolkit]

    def __init__(
        self,
        provider: Optional[Provider],
        provider_name: Optional[str],
        base_url: Optional[str],
        api_key: Optional[SecretStr],
        default_model: Optional[str],
        default_system_role: Optional[str] = smarter_settings.llm_default_system_role,
        default_temperature: Optional[float] = smarter_settings.llm_default_temperature,
        default_max_tokens: Optional[int] = smarter_settings.llm_default_max_tokens,
        valid_chat_completion_models: Optional[list[str]] = None,
        **kwargs,
    ):
        """
        Initialize the SmarterHarnessBase with the given parameters.

        :param provider: The Provider row of the LLM provider.
        :type provider: Provider
        :param provider_name: The name of the LLM provider, e.g. "openai" or "google".
        :type provider_name: str
        :param base_url: The base URL for the LLM provider's API.
        :type base_url: str
        :param api_key: The API key for authenticating with the LLM provider.
        :type api_key: str
        :param default_model: The default model to use for prompt completions.
        :type default_model: str
        :param default_system_role: The default system role to use in the message thread.
        :type default_system_role: str
        :param default_temperature: The default temperature to use for prompt completions.
        :type default_temperature: float
        :param default_max_tokens: The default maximum number of tokens for prompt completions.
        :type default_max_tokens: int
        :param valid_chat_completion_models: A list of valid prompt completion models for the provider_name.
        :type valid_chat_completion_models: list[str]
        """
        super().__init__(
            provider=provider,
            provider_name=provider_name,
            **kwargs,
        )

        # constructor arguments
        self._default_model = None
        self._default_system_role = None
        self._default_temperature = None
        self._default_max_completion_tokens = None

        self._valid_chat_completion_models = None
        self._messages = []

        self._base_url = None
        self._api_key = None

        self.data = None
        self.plugins = None
        self.functions = None

        self.model = None
        self.temperature = None
        self.reasoning_effort = None
        self.model_warnings = set()
        self.max_completion_tokens = None
        self.input_text = None

        self.completion_tokens = None
        self.prompt_tokens = None
        self.total_tokens = None
        self.reference = None

        self.iteration = 1
        self.request_meta_data = {}
        self.first_iteration = {
            _InternalKeys.REQUEST_KEY: None,
            _InternalKeys.RESPONSE_KEY: None,
        }
        self.first_response = None
        self.second_response = None
        self.second_iteration = {
            _InternalKeys.REQUEST_KEY: {_InternalKeys.MESSAGES_KEY: []},
            _InternalKeys.RESPONSE_KEY: {},
            _InternalKeys.MESSAGES_KEY: [],
        }

        # initializations
        self.serialized_tool_calls = None
        self._provider_name = provider_name
        self._base_url = base_url
        self._api_key = api_key.get_secret_value() if api_key else None

        self._default_model = default_model
        self._default_system_role = default_system_role
        self._default_temperature = default_temperature
        self._default_max_completion_tokens = default_max_tokens
        self._valid_chat_completion_models = valid_chat_completion_models

        # the tools offered to the LLM, the prompt's toolkits by name, and the toolkit that offered each function, by
        # its name. They are added per prompt: see toolkits.registry (ADR-050).
        self.tools = None
        self.offered_toolkits = {}
        self.offered_functions = {}

        llm_provider_initialized.send(sender=self)

    @property
    def messages(self) -> Optional[list[SmarterThreadMessage]]:
        """
        Get the list of messages in the prompt.

        This property
        returns the internal _messages attribute.

        :returns: The list of messages.
        :rtype: Optional[list[SmarterThreadMessage]]
        """
        return self._messages

    @messages.setter
    def messages(self, value: list[SmarterThreadMessage]) -> None:
        """
        Set the list of messages in the prompt.

        This property
        sets the internal _messages attribute.

        :param value: The list of messages to set.
        :type value: list[SmarterThreadMessage]

        :returns: None
        :rtype: None
        """
        self._messages = value

    @cached_property
    def formatted_class_name(self) -> str:
        """
        Returns the class name in a formatted string along with the name of this mixin.

        :returns: The formatted class name.
        :rtype: str
        """
        # __package__ is the dotted name of the package that this module is in, i.e. harness.base.
        return f"{SmarterFormattedText.text(str(__package__))}.SmarterHarnessBase[{id(self)}]"


__all__ = ["ProviderState"]
