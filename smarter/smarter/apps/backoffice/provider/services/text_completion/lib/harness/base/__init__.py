"""
The base class of every harness, the code that runs one prompt against an LLM provider.

:class:`SmarterHarnessBase` is built from one class per concern, each in its own module:

- :mod:`.prompt_run`: the prompt that the harness runs, its saved thread, who prompts and pays, and its Provider.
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


class SmarterHarnessBase(ProviderValidation, MessageThread, MessageNotes, ProviderCharges):
    """
    The base class of every harness: the code that runs one prompt of a chat session, from the person's message to the.

    LLM's answer.

    A prompt reaches a harness through the chat api, from the web console's workbench, a deployed LLMClient, or Smarter
    Chat on any web page. The harness holds what every LLM provider needs, whatever its API:

    - the prompt that it runs, its saved thread, who prompts and who pays (:mod:`.prompt_run`);
    - the request, the thread and the responses (:mod:`.state`), and the provider's url, API key and defaults
      (:mod:`.settings`);
    - the checks before a prompt runs (:mod:`.validation`);
    - a new session's thread, with the LLMClient's system prompt and introduction (:mod:`.message_thread`), and the
      notes and errors that a prompt adds to it (:mod:`.notes`);
    - the charges for the tokens that the prompt uses, to each resource, the user, their account and the API key
      (:mod:`.charges`).

    A subclass adds what is particular to one provider's API: how the thread becomes a request, how the request is
    sent, and how the response is read. :class:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.openai.OpenAICompatibleHarness`
    is the harness of every provider whose API is OpenAI-compatible.

    .. code-block:: python

        class MyProviderHarness(SmarterHarnessBase):
            def harness(self, data):
                # build the request from self.messages, send it, read the answer and its tool calls.
                ...
    """

    def personalization_paused(self) -> bool:
        """
        Whether the prompt must not be personalized for its visitor, even though they have a profile.

        A mixin overrides it, e.g. the harness's Interviews, whose questions are the same for everyone. See
        :mod:`smarter.apps.backoffice.visitor.personalization`.

        :returns: False: a harness personalizes every prompt of a profiled visitor.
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
    "SmarterHarnessBase",
    "example_prompts_message",
    "introduction_messages",
    "llmclient_example_prompts",
    "llmclient_welcome_message",
]
