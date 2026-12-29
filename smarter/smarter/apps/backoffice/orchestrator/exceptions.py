"""
Provides :class:`SmarterOrchestratorException`, the base class of the orchestrator app's exceptions.

The exceptions of a run are defined where they are raised, in :mod:`smarter.apps.backoffice.orchestrator.runtime` and
:mod:`smarter.apps.backoffice.orchestrator.semantic_router`.
"""

from smarter.common.exceptions import SmarterException


class SmarterOrchestratorException(SmarterException):
    """
    Base class of the exceptions that the orchestrator app raises.

    Catch it to handle any reason for which a run could not start, or failed.
    """
