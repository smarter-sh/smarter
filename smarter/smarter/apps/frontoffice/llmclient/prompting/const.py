"""Constants of the prompts that the platform's own code sends."""

CHAT_CONTRACT_V2 = "chat-contract-v2"
"""The value of the ``X-Smarter-Capabilities`` header that requests version 2 of the chat API's contract."""


PLATFORM_IP_ADDRESS = "127.0.0.1"
"""The IP address of the sessions that :func:`~.in_process.new_session` creates, which have no client."""


__all__ = ["CHAT_CONTRACT_V2", "PLATFORM_IP_ADDRESS"]
