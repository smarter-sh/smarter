"""
The loaders of the prompt's toolkits, in the order in which their tools are offered to the LLM (ADR-050).

A loader is a function in the app that owns a kind of tool. It takes the prompt's harness, as a
:class:`~smarter.apps.backoffice.llmtool.toolkit.ToolkitHost`, and returns the prompt's toolkit of that kind, or None
when the prompt has none, e.g. an LLMClient without MCP servers. The harness offers the toolkit's tools, and asks it
about each call of them, so it never imports the app of a kind of tool. A new kind of tool is a toolkit and a loader in
its app, and one line here.

There are two lists, offered at different moments of a prompt:

- :data:`RESOURCE_TOOLKIT_LOADERS`: the tools of the LLMClient's resources, which an Interview offers too, for the
  tools that its steps name;
- :data:`BUILT_IN_TOOLKIT_LOADERS`: the tools that Smarter answers itself, e.g. the memory tools.

The plugins' toolkit and an Interview's cart have no loader: the harness offers a plugin's tool once the plugin's
selector picks it, and an Interview's cart step offers the cart's tools while it waits.
"""

from dataclasses import dataclass
from typing import Callable, Optional

from django.utils.module_loading import import_string

from .toolkit import Toolkit, ToolkitHost


@dataclass(frozen=True)
class ToolkitLoader:
    """One kind of toolkit, and the function that loads it."""

    name: str
    """The toolkit's name, by which the harness keeps it for the prompt, e.g. ``mcp``."""

    path: str
    """The dotted path of the function that loads it, which takes a ToolkitHost and returns a Toolkit or None."""

    def load(self, host: ToolkitHost) -> Optional[Toolkit]:
        """
        Load the prompt's toolkit of this kind.

        The function is imported here, when the first prompt needs it, so that this module imports no toolkit's app.

        :param host: The prompt's harness.
        :returns: The toolkit, or None if the prompt has none of this kind.
        """
        load_function: Callable[[ToolkitHost], Optional[Toolkit]] = import_string(self.path)
        toolkit = load_function(host)
        return toolkit


MCP = "mcp"
"""The name of the toolkit of the LLMClient's MCP servers."""

EXTENSIONS = "extensions"
"""The name of the toolkit of the LLMClient's Smarter Extensions."""

VECTORSEARCHES = "vectorsearches"
"""The name of the toolkit of the LLMClient's vector searches."""

MEMORY = "memory"
"""The name of the toolkit that remembers facts about a visitor."""

ACTIONS = "actions"
"""The name of the toolkit that sends email and Slack messages."""

MEDIA = "media"
"""The name of the toolkit that makes images and speech."""

ATTACHMENTS = "attachments"
"""The name of the toolkit that opens the files attached to the chat."""

AGENTS = "agents"
"""The name of the toolkit that asks other LLMClients."""

APP_BUILDER = "app_builder"
"""The name of the toolkit of the App Builder."""

CART = "cart"
"""The name of an order Interview's cart, which its cart step offers.

It has no loader.
"""
PLUGINS = "plugins"
"""The name of the LLMClient's plugins' toolkit, which the harness builds.

It has no loader.
"""

RESOURCE_TOOLKIT_LOADERS: tuple[ToolkitLoader, ...] = (
    ToolkitLoader(MCP, "smarter.apps.backoffice.mcpclient.toolkit_loader.load_toolkit"),
    ToolkitLoader(EXTENSIONS, "smarter.apps.backoffice.llmtool.extension.toolkit_loader.load_toolkit"),
    ToolkitLoader(VECTORSEARCHES, "smarter.apps.backoffice.vectorsearch.toolkit_loader.load_toolkit"),
)
"""The toolkits of the LLMClient's resources: its MCP servers, Extensions and Vectorsearches."""

BUILT_IN_TOOLKIT_LOADERS: tuple[ToolkitLoader, ...] = (
    ToolkitLoader(MEMORY, "smarter.apps.backoffice.visitor.memories.toolkit_loader.load_toolkit"),
    ToolkitLoader(ACTIONS, "smarter.apps.backoffice.llmtool.actions.toolkit_loader.load_toolkit"),
    ToolkitLoader(MEDIA, "smarter.apps.backoffice.llmtool.media.toolkit_loader.load_toolkit"),
    ToolkitLoader(ATTACHMENTS, "smarter.apps.backoffice.llmtool.attachments.toolkit_loader.load_toolkit"),
    ToolkitLoader(AGENTS, "smarter.apps.backoffice.llmtool.agents.toolkit_loader.load_toolkit"),
    ToolkitLoader(APP_BUILDER, "smarter.apps.frontoffice.appbuilder.assistant.toolkit_loader.load_toolkit"),
)
"""The tools that Smarter answers itself: memory, actions, media, attachments, agents and App Builder's."""


def toolkit_loader(name: str) -> ToolkitLoader:
    """
    Return the loader of a toolkit, by its name.

    :param name: The toolkit's name, e.g. :data:`MCP`.
    :returns: Its loader.
    :raises KeyError: If no loader has the name.
    """
    for loader in RESOURCE_TOOLKIT_LOADERS + BUILT_IN_TOOLKIT_LOADERS:
        if loader.name == name:
            return loader
    raise KeyError(name)


__all__ = [
    "ACTIONS",
    "AGENTS",
    "APP_BUILDER",
    "ATTACHMENTS",
    "BUILT_IN_TOOLKIT_LOADERS",
    "CART",
    "EXTENSIONS",
    "MCP",
    "MEDIA",
    "MEMORY",
    "PLUGINS",
    "RESOURCE_TOOLKIT_LOADERS",
    "VECTORSEARCHES",
    "ToolkitLoader",
    "toolkit_loader",
]
