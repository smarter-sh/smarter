"""
The exceptions that brokers raise if a command can't be executed.

A broker executes the commands of the cli, such as ``apply``, ``get`` and ``delete``, for one kind of resource. If a
command fails, the broker raises the subclass of :class:`SAMBrokerError` that describes the reason, and the cli api
responds with the corresponding HTTP status:

- :class:`SAMBrokerDependenciesError`: ``400 Bad Request``
- :class:`SAMBrokerPermissionError`: ``403 Forbidden``
- :class:`SAMBrokerNotFoundError`: ``404 Not Found``
- :class:`SAMBrokerReadOnlyError`: ``405 Method Not Allowed``
- :class:`SAMBrokerInternalError`: ``500 Internal Server Error``
- :class:`SAMBrokerNotImplementedError`: ``501 Not Implemented``
- :class:`SAMBrokerNotReadyError`: ``503 Service Unavailable``

The base class of the brokers is :class:`smarter.apps.core.manifest.broker.AbstractBroker`. It isn't in this package,
because it depends on the apps.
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
