"""
Provides :class:`SmarterLLMHostException`, the base class of the llmhost app's exceptions.

The service layer's exceptions derive from it: see :mod:`smarter.apps.backoffice.llmhost.services.exceptions`.
"""

from smarter.common.exceptions import SmarterException


class SmarterLLMHostException(SmarterException):
    """Base class for all llmhost exceptions."""
