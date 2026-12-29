"""The base exception of the llmclient app."""

from smarter.common.exceptions import SmarterException


class SmarterLLMClientException(SmarterException):
    """
    The base class of the llmclient app's exceptions.

    The app's API views also raise it directly, when they have no helper for a request's LLMClient or chat session.
    """
