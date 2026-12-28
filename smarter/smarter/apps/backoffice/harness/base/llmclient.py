"""
What the harness reads of a prompt's LLMClient, as a protocol.

The LLMClient app is a front-office app, which the harness never imports (ADR-056). The harness receives the LLMClient
from the prompt that it runs, and :class:`PromptLLMClient` gives the type checkers the attributes that it uses of it.
"""

from typing import Optional, Protocol


class PromptLLMClient(Protocol):
    """
    The attributes and methods of a prompt's LLMClient that the harness's type checkers must know.

    :class:`~smarter.apps.frontoffice.llmclient.models.LLMClient` satisfies it without inheriting from it, as any object
    with the same attributes does.
    """

    @property
    def default_system_role(self) -> Optional[str]:
        """
        Return the instructions that the LLM follows.

        :returns: The LLMClient's system role, or None if it sets none.
        """
        ...

    @property
    def default_system_role_enhanced(self) -> str:
        """
        Return the instructions that the LLM follows, after the date and time.

        :returns: The system role that a new session's thread starts with.
        """
        ...

    def tools_receive_end_user(self) -> bool:
        """
        Return whether a tool of the LLMClient's MCPClients or Extensions may receive the signed-in user's id.

        :returns: True if a tool's result may depend on who asks.
        """
        ...


__all__ = ["PromptLLMClient"]
