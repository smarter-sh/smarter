"""
Build each request that a prompt sends to the LLM, and handle each response that comes back.

These modules are a chain of mixins, each built on the one before:

- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.request_response.requests`: the first request of a prompt, with the conversation and the tools that the
  LLM may call, and the second, after each round of tool calls, with their results.
- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.request_response.responses`: each response, charged, added to the thread, and recorded for the journal
  and the ``chat_response`` signal. A provider's error is added to the thread as a Smarter error.
- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.request_response.completion`: the prompt's final response, as the chat api returns it, and the request
  body in the Provider's own api format, which the workbench lets the prompt engineer download.

The rest of the harness uses only what this package exports: :class:`RequestResponseMixin`, the last of the chain.
"""

from .completion import RequestResponseMixin

__all__ = ["RequestResponseMixin"]
