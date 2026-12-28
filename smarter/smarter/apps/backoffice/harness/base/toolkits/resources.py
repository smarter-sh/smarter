"""
Offer the LLM all of a prompt's tools: those of the LLMClient's resources, and Smarter's built-in ones.

- **Resources** are what the LLMClient's manifest lists: plugins, MCPClients, Extensions and Vectorsearches.
- **Built-in tools** are those that Smarter answers itself: memory, actions such as an email, media, and other
  LLMClients that act as agents.

The loaders in :mod:`smarter.apps.backoffice.llmtool.toolkit_loaders` create the toolkits, so that this module imports
none of the apps that define them (ADR-050).

Some tools need to know who the user is, and are left out of a session without a signed-in user.
:meth:`ToolkitsMixin.report_signed_in_only_tools` names them in a note.
"""

from smarter.apps.backoffice.llmtool.end_user import current_end_user
from smarter.apps.backoffice.llmtool.toolkit import SignedInOnlyTools
from smarter.apps.backoffice.llmtool.toolkit_loaders import (
    BUILT_IN_TOOLKIT_LOADERS,
    RESOURCE_TOOLKIT_LOADERS,
)
from smarter.lib.typing import required

from .plugins import (
    PluginToolsMixin,
)


class ToolkitsMixin(PluginToolsMixin):
    """
    Offers the LLM the tools of the LLMClient's resources, and Smarter's built-in ones.

    Each kind of tool is loaded into its toolkit, whose tools are offered to the LLM, and which answers the LLM's calls
    of them. See :class:`~.tool_calls.ToolCallsMixin`.
    """

    def offer_resource_tools(self, input_text: str) -> None:
        """
        Offer the LLM the tools of the LLMClient's resources: its plugins, MCP servers, Extensions and Vectorsearches.

        :param input_text: The text that the plugins are selected by, e.g. the user's message.
        """
        # add plugins to the prompt if any are selected
        if self.plugins:
            user_profile = required(self.user_profile, "user_profile")
            for plugin in self.plugins:
                if plugin.uses_end_user and current_end_user() is None:
                    # see report_signed_in_only_tools().
                    continue
                if plugin.selected(user=user_profile.user, input_text=input_text, messages=self.messages):
                    self.handle_plugin_selected(plugin=plugin)

        # the tools of the llmclient's MCP servers, Extensions and Vectorsearches.
        self.offer_toolkits(RESOURCE_TOOLKIT_LOADERS)

    def offer_built_in_tools(self) -> None:
        """
        Offer the LLM the tools that Smarter answers itself: memory, actions, media and agents.

        A tool that a result already in the thread rules out, e.g. the one that saves a fact, is withdrawn at once.
        """
        self.offer_toolkits(BUILT_IN_TOOLKIT_LOADERS)
        self.withdraw_tools_after_results()

    def report_signed_in_only_tools(self) -> None:
        """
        Append a note that names the tools that were left out because no user is signed in.

        The LLM isn't told: the message is for the people who read the chat. See
        :mod:`smarter.apps.backoffice.llmtool.end_user`.
        """
        if current_end_user() is not None:
            return
        left_out = [str(plugin.name) for plugin in self.plugins or [] if plugin.uses_end_user]
        for toolkit in self.offered_toolkits.values():
            if isinstance(toolkit, SignedInOnlyTools):
                left_out.extend(toolkit.signed_in_only)
        if not left_out:
            return
        names = ", ".join(left_out)
        self.append_note(f"Smarter left out these tools, which need a signed-in user: {names}")


__all__ = ["ToolkitsMixin"]
