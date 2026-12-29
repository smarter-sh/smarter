"""
Functions with which the platform's own code prompts an LLMClient.

Some features of the platform are Smarter AI applications themselves. For example, LLMClients choose and draw the doodle
on the sign-in page (:mod:`smarter.apps.frontoffice.doodle.editor`), and carry out the steps of an Orchestrator's run
(:mod:`smarter.apps.backoffice.orchestrator.runtime`). There are two ways to prompt an LLMClient.

**In-process**

The code calls the same provider handler as the chat API, without an API key or an HTTP request. The prompt runs as the
LLMClient's owner, and the LLMClient's system prompt, plugins, guardrails, budgets and chat history apply. Most features
use this way.

- :func:`new_session` creates a chat session.
- :func:`send_message` sends a message in a session, which retains the conversation.
- :func:`prompt_in_process` sends one message in a new session.
- :func:`send_decision` completes a prompt that waited for a person's approval of a tool call. See
  :mod:`smarter.apps.backoffice.llmtool.approvals`.

.. code-block:: python

    result = prompt_in_process(llmclient, "Who approves vacations?", url=url, user_agent="smarter-example")
    answer = assistant_text(result)

**Through the chat API**

The code sends the requests that any other client would send, which also tests the API. ``manage.py verify_stackademy``
does this.

- :func:`single_use_api_key` creates an API key, and deletes it afterwards.
- :func:`prompt_llmclient` sends one prompt in a new session.

**Helpers**

- :func:`assistant_text` returns the LLM's answer from a result, and :func:`extract_json_object` the JSON object in an
  answer.
- :func:`smarter_llmclient` finds an LLMClient of the Smarter account by its name.
- :func:`prompt_context` provides the LLM's tools with the context of a prompt, such as who sent it. The chat API's view
  uses it too.

A prompt that fails raises :class:`SmarterLLMClientPromptError`.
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
