"""
Provides :class:`SmarterGuardrailException`, the base class of the guardrail app's exceptions.

The exceptions that the running of a guardrail raises are separate: see
:mod:`smarter.apps.backoffice.guardrail.services.exceptions`.
"""

from smarter.common.exceptions import SmarterException


class SmarterGuardrailException(SmarterException):
    """Base class for all guardrail exceptions."""
