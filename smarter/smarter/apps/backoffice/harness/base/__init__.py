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
- :mod:`.tools`: which toolkit answers each of the LLM's tool calls.

:mod:`.introduction` builds the messages that start a new session.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.toolkit import Toolkit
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
from .tools import ToolCallDispatcher
from .validation import ProviderValidation


class SmarterHarnessBase(ProviderValidation, MessageThread, MessageNotes, ProviderCharges):
    """
    The base class of every harness, the code that runs one prompt of a chat session.

    A harness takes a person's message to the LLM and brings back its answer. A prompt reaches it through the chat
    api, from the web console's workbench, a deployed LLMClient, or Smarter Chat on any web page. The harness holds
    what every LLM provider needs, whatever its API:

    - the prompt that it runs, its saved thread, who prompts and who pays (:mod:`.prompt_run`);
    - the request, the thread and the responses (:mod:`.state`), and the provider's url, API key and defaults
      (:mod:`.settings`);
    - the checks before a prompt runs (:mod:`.validation`);
    - a new session's thread, with the LLMClient's system prompt and introduction (:mod:`.message_thread`), and the
      notes and errors that a prompt adds to it (:mod:`.notes`);
    - the charges for the tokens that the prompt uses, to each resource, the user, their account and the API key
      (:mod:`.charges`);
    - the answers to the LLM's tool calls, from whichever toolkit owns the function that it called (:mod:`.tools`).

    The rules of a prompt's lifecycle are mixins in this package too: the tools that the LLM is offered
    (:mod:`.toolkits`), its tool calls (:mod:`.tool_calls`), confirmations, caching, guardrails, the Interview and side
    by side. :class:`~smarter.apps.backoffice.harness.harness.SmarterHarness` is built from them, and runs every prompt
    for every provider. What is particular to one provider's API, how a request is sent and how its errors read, is the
    Provider's :class:`~smarter.apps.backoffice.provider.services.text_completion.apis.base.ProviderApi` (ADR-045).
    """

    def personalization_paused(self) -> bool:
        """
        Return whether the prompt must not be personalized for its visitor, even though they have a profile.

        A mixin overrides it, e.g. the harness's Interviews, whose questions are the same for everyone. See
        :mod:`smarter.apps.backoffice.visitor.personalization`.

        :returns: False: a harness personalizes every prompt of a profiled visitor.
        """
        return False

    def toolkits(self) -> list[Optional[Toolkit]]:
        """
        Return the prompt's toolkits, in the order in which they are asked whether they own a function.

        A subclass that offers the LLM tools overrides it.

        :returns: The toolkits, of which those that the prompt doesn't have are None. None here: a harness that offers
            no tools has none.
        """
        return []

    def tool_dispatcher(self) -> ToolCallDispatcher:
        """
        Return the dispatcher that answers the LLM's tool calls with the prompt's toolkits (:meth:`toolkits`).

        It is built at each use, from the toolkits as they are then, since a prompt adds and removes toolkits as it
        runs, e.g. an Interview's cart.

        :returns: The dispatcher.
        """
        return ToolCallDispatcher(self.toolkits())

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
            """
            Remove the None values of a dictionary or list, at every depth.

            :param obj: A dictionary, a list or any other value.
            :returns: A new dictionary or list. Any other value is returned unchanged.
            """
            if isinstance(obj, dict):
                return {k: _prune(v) for k, v in obj.items() if v is not None}
            if isinstance(obj, list):
                return [_prune(item) for item in obj if item is not None]
            return obj

        return {k: _prune(v) for k, v in data.items() if v is not None}


__all__ = [
    "EXAMPLE_PROMPTS_HEADING",
    "SmarterHarnessBase",
    "ToolCallDispatcher",
    "example_prompts_message",
    "introduction_messages",
    "llmclient_example_prompts",
    "llmclient_welcome_message",
]
