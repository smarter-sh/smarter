"""The error of a prompt that the platform's own code sent."""

from smarter.apps.frontoffice.llmclient.exceptions import SmarterLLMClientException


class SmarterLLMClientPromptError(SmarterLLMClientException):
    """A prompt to an LLMClient failed, or its response wasn't a valid prompt response."""


__all__ = ["SmarterLLMClientPromptError"]
