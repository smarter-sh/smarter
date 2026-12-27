"""
The exceptions of the SAM brokers.

The base class of the brokers is :class:`smarter.apps.core.manifest.broker.AbstractBroker`.
"""

from .error_classes import (
    SAMBrokerDependenciesError,
    SAMBrokerError,
    SAMBrokerInternalError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMBrokerNotReadyError,
    SAMBrokerPermissionError,
    SAMBrokerReadOnlyError,
)

__all__ = [
    "SAMBrokerError",
    "SAMBrokerReadOnlyError",
    "SAMBrokerNotImplementedError",
    "SAMBrokerNotReadyError",
    "SAMBrokerNotFoundError",
    "SAMBrokerDependenciesError",
    "SAMBrokerPermissionError",
    "SAMBrokerInternalError",
]
