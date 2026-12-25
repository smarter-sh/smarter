"""
Choose the tools that a prompt offers the LLM, and keep them in toolkits that answer the LLM's tool calls.

An LLMClient reaches data and services through tools: its plugins, MCP servers, Extensions and Vectorsearches.
Smarter adds its own, when they apply: the cart of an order Interview, the memory tools with which the LLM remembers
facts about a visitor, the action tools with which it does something outside the chat, e.g. send an email, the media
tools, and the agent tools with which it asks another LLMClient. Each kind is a toolkit, loaded by a loader in the app
that owns it (see :mod:`smarter.apps.backoffice.llmtool.toolkit_loaders`, and ADR-050), which holds the tools'
definitions, offered in the request, and answers the LLM's calls of them. When the LLM calls a tool,
:mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.tool_calls` asks the toolkit that
offered it.

Some tools are left out, and the person is told why: an MCP tool whose definition changed since it was approved, or
that a definition guardrail blocked, and the tools that need to know who the person is, in an anonymous session. The
MCP servers' instructions are added to the system prompt.

These modules are a chain of mixins, each built on the one before:

- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.toolkits.registry`: the prompt's toolkits, by name, and the functions that each one offered.
- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.toolkits.plugins`: the LLMClient's selected plugins.
- :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.toolkits.resources`: the LLMClient's resources' toolkits and Smarter's built-in ones, offered together.

The rest of the harness uses only what this package exports: :class:`ToolkitsMixin`, the last of the chain.
"""

from .resources import ToolkitsMixin

__all__ = ["ToolkitsMixin"]
