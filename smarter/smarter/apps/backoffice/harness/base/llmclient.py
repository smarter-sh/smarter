"""
What the harness reads of a prompt's LLMClient, as a protocol.

The LLMClient app is a front-office app, which the harness never imports (ADR-056). The harness receives the LLMClient
from the prompt that it runs, and :class:`PromptLLMClient` gives the type checkers the attributes that it uses of it.
"""

from typing import Optional, Protocol


class PromptLLMClient(Protocol):
    """The part of a prompt's :class:`~smarter.apps.frontoffice.llmclient.models.LLMClient` that the harness reads."""

    @property
    def default_system_role(self) -> Optional[str]:
        """The instructions that the LLM follows."""
        ...

    @property
    def default_system_role_enhanced(self) -> str:
        """The instructions that the LLM follows, after the date and time."""
        ...

    def tools_receive_end_user(self) -> bool:
        """
        Return whether a tool of the LLMClient's MCPClients or Extensions may receive the signed-in user's id.

        :returns: True if a tool's result may depend on who asks.
        """
        ...


__all__ = ["PromptLLMClient"]
