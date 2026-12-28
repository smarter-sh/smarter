"""The base exception of the llmclient app's Celery tasks."""

from smarter.apps.frontoffice.llmclient.exceptions import SmarterLLMClientException


class LLMClientTaskError(SmarterLLMClientException):
    """The base class of the errors of the llmclient app's Celery tasks."""
