"""
Choose the tools that a prompt offers the LLM, and keep them in toolkits that answer the LLM's tool calls.

An LLMClient reaches data and services through tools: its plugins, MCP servers, Extensions and Vectorsearches. Smarter
adds its own, when they apply: the cart of an order Interview, the memory tools with which the LLM remembers facts
about a visitor, and the action tools with which it does something outside the chat, e.g. send an email. :class:`ToolkitsMixin` loads each kind into a toolkit, which holds the tools' definitions, offered in
the request, and the functions that run them. When the LLM calls a tool, :mod:`.tool_calls` asks the toolkits which
one owns it.

Some tools are left out, and the person is told why: an MCP tool whose definition changed since it was approved, or
that a definition guardrail blocked, and the tools that need to know who the person is, in an anonymous session. The
MCP servers' instructions are added to the system prompt.

These modules are a chain of mixins, each built on the one before:

- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.toolkits.registry`: the prompt's toolkits, and the names of their tools.
- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.toolkits.plugins`: the LLMClient's selected plugins.
- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.toolkits.mcp`: its MCP servers, their instructions, and the tools left out.
- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.toolkits.extensions`: its Extensions.
- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.toolkits.vectorsearches`: its Vectorsearches.
- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.toolkits.cart`: the cart of an order Interview.
- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.toolkits.memories`: the memory tools.
- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.toolkits.actions`: the action tools, e.g. the one that sends an email.
- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.toolkits.resources`: all of them, offered together.

The rest of the harness uses only what this package exports: :class:`ToolkitsMixin`, the last of the chain.
"""

from .resources import ToolkitsMixin

__all__ = ["ToolkitsMixin"]
