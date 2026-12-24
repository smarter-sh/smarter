"""Celery task exceptions for llmclient app."""

from smarter.apps.frontoffice.llmclient.exceptions import SmarterLLMClientException


class LLMClientTaskError(SmarterLLMClientException):
    """Base class for LLMClient task exceptions."""
