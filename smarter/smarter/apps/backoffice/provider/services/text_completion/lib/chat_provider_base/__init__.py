"""
The base class of the text completion providers.

:class:`SmarterChatProviderBase` is built from one class per concern, each in its own module:

- :mod:`.state`: the constructor, and the attributes that hold the request, the thread and the responses.
- :mod:`.settings`: the provider's url, API key, and the defaults of a prompt.
- :mod:`.validation`: the checks before a prompt runs.
- :mod:`.message_thread`: the message thread of a new session.
- :mod:`.notes`: the messages, notes and errors that a prompt adds to the thread.
- :mod:`.charges`: the charges for the tokens that a prompt uses.

:mod:`.introduction` builds the messages that start a new session.
"""

from smarter.common.exceptions import SmarterValueError
from smarter.lib.typing import SmarterDictType

from .charges import ProviderCharges
from .introduction import (
    EXAMPLE_PROMPTS_HEADING,
    example_prompts_message,
    introduction_messages,
    llmclient_example_prompts,
    llmclient_welcome_message,
)
from .message_thread import MessageThread
from .notes import MessageNotes
from .validation import ProviderValidation


class SmarterChatProviderBase(ProviderValidation, MessageThread, MessageNotes, ProviderCharges):
    """
    Base class for all Smarter prompt providers.

    This class defines the core interface and shared logic for prompt providers
    that interact with LLMClients via the Smarter API, including both the
    Reactapp and deployed LLMClients accessible through named URLs. It is
    designed to be subclassed by specific provider_name implementations.

    The API is largely a superset of the OpenAI prompt completion API, with
    additional properties and methods for configuring the Reactapp and for
    managing additional message content types that are proprietary to Smarter.

    **Key Features:**

        - Provides a unified interface for prompt providers, supporting both OpenAI-compatible and proprietary Smarter features.
        - Handles message thread management, including system prompts, user/assistant messages, and plugin/tool messages.
        - Supports tools from plugins, MCPClients and extensions.
        - Manages provider_name configuration, validation, and readiness checks.
        - Tracks token usage and charge creation for billing/auditing.

    **Usage:**

        Subclass this base class to implement a new prompt provider_name. Override or extend methods as needed for provider_name-specific logic.

    **Example:**
        .. code-block:: python

            class MyProvider(SmarterChatProviderBase):
                def my_custom_method(self):
                    # Custom logic here
                    pass
    """

    def personalization_paused(self) -> bool:
        """
        Whether the prompt must not be personalized for its visitor, even though they have a profile.

        A mixin overrides it, e.g. the harness's Interviews, whose questions are the same for everyone. See
        :mod:`smarter.apps.backoffice.visitor.personalization`.

        :returns: False: a provider personalizes every prompt of a profiled visitor.
        """
        return False

    def prune_empty_values(self, data: SmarterDictType) -> SmarterDictType:
        """
        Remove empty values from a dictionary.

        Some
        LLM providers, including MetaAI and GoogleAI
        will break if empty values are present in the
        completion request body.

        :param data: The completion request body.
        :returns: A copy of ``data`` without its ``None`` values, at every depth.
        :raises SmarterValueError: If ``data`` is not a dictionary.
        """
        if not isinstance(data, dict):
            raise SmarterValueError(f"{self.formatted_class_name}: data must be a dictionary")

        def _prune(obj: object) -> object:
            if isinstance(obj, dict):
                return {k: _prune(v) for k, v in obj.items() if v is not None}
            if isinstance(obj, list):
                return [_prune(item) for item in obj if item is not None]
            return obj

        return {k: _prune(v) for k, v in data.items() if v is not None}


__all__ = [
    "EXAMPLE_PROMPTS_HEADING",
    "SmarterChatProviderBase",
    "example_prompts_message",
    "introduction_messages",
    "llmclient_example_prompts",
    "llmclient_welcome_message",
]
