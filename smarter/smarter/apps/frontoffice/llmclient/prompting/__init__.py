"""
Prompt an LLMClient from the platform's own code, through its chat api.

Some of the platform's features are Smarter AI applications themselves: the sign-in page's doodle
(:mod:`smarter.apps.frontoffice.doodle.editor`) is chosen and drawn by LLMClients, an Orchestrator's run
(:mod:`smarter.apps.backoffice.orchestrator.runtime`) prompts its harness LLMClients, and ``manage.py
verify_stackademy`` checks that the Stackademy LLMClients work. There are two ways to prompt one.

**In-process**, through the provider's handler that the chat api calls, as the LLMClient's owner:
its system prompt, plugins, guardrails, budgets and chat history all apply, as they would to a
person's prompt, without an api key or an http request. The doodle and the orchestrator do this.

- :func:`new_session` creates a ``Prompt`` session of an LLMClient, owned by its owner.
- :func:`send_message` sends one message in a session, which keeps the conversation.
- :func:`prompt_in_process` sends one message in a new session.

Both ways, and the chat api's own view, run the prompt inside :func:`prompt_context`, which tells the LLM's tools
who is chatting, in which session, and what the session's client can display. A prompt that waited for an approver is
finished by :func:`send_decision`, in a Celery worker, with the context that its request recorded. See
:mod:`smarter.apps.backoffice.llmtool.approvals`.

**Through the chat api**, as any client does, which tests the api itself. ``verify_stackademy``
does this.

- :func:`single_use_api_key` creates an api key of the LLMClient's owner, and deletes it afterwards.
- :func:`prompt_llmclient` sends one prompt in a new session, and returns the prompt's result.

Either way, :func:`assistant_text` returns the LLM's answer, and :func:`extract_json_object` the
JSON object in it, for an LLMClient that is asked to answer in JSON.

The package's modules:

- :mod:`~smarter.apps.frontoffice.llmclient.prompting.context`: :func:`prompt_context`.
- :mod:`~smarter.apps.frontoffice.llmclient.prompting.in_process`: :func:`new_session`, :func:`send_message`, :func:`send_decision` and
  :func:`prompt_in_process`.
- :mod:`~smarter.apps.frontoffice.llmclient.prompting.chat_api`: :func:`single_use_api_key` and :func:`prompt_llmclient`.
- :mod:`~smarter.apps.frontoffice.llmclient.prompting.answers`: :func:`assistant_text` and :func:`extract_json_object`.
- :mod:`~smarter.apps.frontoffice.llmclient.prompting.llmclients`: :func:`smarter_llmclient`, the Smarter account's own LLMClients.
- :mod:`~smarter.apps.frontoffice.llmclient.prompting.const` and :mod:`~smarter.apps.frontoffice.llmclient.prompting.errors`: the constants and :class:`SmarterLLMClientPromptError`.
"""

from .answers import assistant_text, extract_json_object
from .chat_api import prompt_llmclient, single_use_api_key
from .const import PLATFORM_IP_ADDRESS
from .context import prompt_context
from .errors import SmarterLLMClientPromptError
from .in_process import new_session, prompt_in_process, send_decision, send_message
from .llmclients import smarter_llmclient

__all__ = [
    "PLATFORM_IP_ADDRESS",
    "SmarterLLMClientPromptError",
    "assistant_text",
    "extract_json_object",
    "new_session",
    "prompt_context",
    "prompt_in_process",
    "prompt_llmclient",
    "send_decision",
    "send_message",
    "single_use_api_key",
    "smarter_llmclient",
]
