"""The exception for a failed prompt that the platform's own code sent."""

from smarter.apps.frontoffice.llmclient.exceptions import SmarterLLMClientException


class SmarterLLMClientPromptError(SmarterLLMClientException):
    """A prompt that the platform sent to an LLMClient failed, or its response was invalid."""


__all__ = ["SmarterLLMClientPromptError"]
