"""Offer the LLM the tools of all of the LLMClient's resources, and say which a session without a signed-in user lacks."""

from smarter.apps.backoffice.llmtool.end_user import current_end_user
from smarter.lib.typing import required

from .memories import (
    MemoryToolsMixin,
)


class ToolkitsMixin(MemoryToolsMixin):
    """
    Add the tools of the LLMClient's plugins, MCP servers, extensions and Vectorsearches to a prompt's request.

    Each kind of tool is loaded into its toolkit, whose tools are offered to the LLM, and whose
    functions answer the LLM's tool calls. See :class:`~.tool_calls.ToolCallsMixin`.
    """

    def offer_resource_tools(self, input_text: str) -> None:
        """
        Offer the LLM the tools of the LLMClient's resources: its plugins, MCP servers, extensions and Vectorsearches.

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

        # add the tools and instructions of the llmclient's MCP servers
        self.handle_mcp_clients()

        # add the tools of the llmclient's extensions
        self.handle_extensions()

        # add a search tool for each of the llmclient's vectorsearches
        self.handle_vectorsearches()

    def report_signed_in_only_tools(self) -> None:
        """
        Say which tools Smarter left out of an anonymous session, because they need to know who the user is.

        The LLM isn't told: the message is for the people who read the chat. See :mod:`smarter.apps.backoffice.llmtool.end_user`.
        """
        if current_end_user() is not None:
            return
        left_out = [str(plugin.name) for plugin in self.plugins or [] if plugin.uses_end_user]
        if self.mcp_toolkit is not None:
            left_out.extend(self.mcp_toolkit.signed_in_only)
        if self.extension_toolkit is not None:
            left_out.extend(self.extension_toolkit.signed_in_only)
        if not left_out:
            return
        names = ", ".join(left_out)
        self.append_note(f"Smarter left out these tools, which need a signed-in user: {names}")


__all__ = ["ToolkitsMixin"]
