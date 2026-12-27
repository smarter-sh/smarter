"""
The exceptions that SAM brokers raise.

The message of each exception includes the kind of resource and the cli command, e.g.
``Smarter API Plugin manifest broker: describe() not implemented error.``. The cli api returns the class name of the
exception, by which clients can distinguish the errors.
"""

from typing import ClassVar, Optional, Union

from smarter_types import SmarterJournalCliCommands, SmarterJournalThings

from smarter.lib.manifest.exceptions import SAMException


class SAMBrokerError(SAMException):
    """
    The base class of the exceptions that a broker raises if it can't execute a command.

    The message begins with the kind of resource and the command, so that the user can determine which part of a request
    failed:

    .. code-block:: python

        raise SAMBrokerNotFoundError("No Secret is named my_secret.", thing=self.kind, command=command)
        # Smarter API Secret manifest broker: describe() not found error.  No Secret is named my_secret.

    Raise a subclass, which determines the HTTP status of the response.

    :param message: The description of the error, for the user.
    :param thing: The kind of resource, e.g. ``Plugin``.
    :param command: The cli command, e.g. ``describe``.
    :param stack_trace: The stack trace, if any.
    """

    error_label: ClassVar[str] = "unidentified error"
    """The type of error, which is part of :attr:`get_formatted_err_message`."""

    thing: Optional[Union[SmarterJournalThings, str]] = None
    """The kind of resource that the command was about."""

    command: Optional[SmarterJournalCliCommands] = None
    """The cli command that failed."""

    stack_trace: Optional[str] = None
    """The stack trace of the original error, if any."""

    def __init__(
        self,
        message: Optional[str] = None,
        thing: Optional[Union[SmarterJournalThings, str]] = None,
        command: Optional[SmarterJournalCliCommands] = None,
        stack_trace: Optional[str] = None,
    ):
        self.thing = thing
        self.command = command
        self.stack_trace = stack_trace
        super().__init__(message or "")

    @property
    def get_formatted_err_message(self) -> str:
        """The complete error message: kind, command, :attr:`error_label` and description."""
        msg = f"Smarter API {self.thing} manifest broker: {self.command}() {self.error_label}."
        if self.message:
            msg += "  " + self.message
        return msg


class SAMBrokerReadOnlyError(SAMBrokerError):
    """
    Raised if a command would modify a resource that the user can only read.

    The cli api responds with ``405 Method Not Allowed``.
    """

    error_label: ClassVar[str] = "read-only error"


class SAMBrokerNotImplementedError(SAMBrokerError):
    """
    Raised if the kind of resource doesn't support the command, e.g. ``deploy`` for a Secret.

    The cli api responds with ``501 Not Implemented``.
    """

    error_label: ClassVar[str] = "not implemented error"


class SAMBrokerNotReadyError(SAMBrokerError):
    """
    Raised if the broker lacks something that the command requires, e.g. a loaded manifest or a user profile.

    The cli api responds with ``503 Service Unavailable``.
    """

    error_label: ClassVar[str] = "not ready error"


class SAMBrokerNotFoundError(SAMBrokerError):
    """
    Raised if the resource that the command refers to doesn't exist, or isn't visible to the user.

    The cli api responds with ``404 Not Found``.
    """

    error_label: ClassVar[str] = "not found error"


class SAMBrokerDependenciesError(SAMBrokerError):
    """
    Raised if a resource can't be deleted because other resources depend on it.

    The user must delete or change those resources first. The cli api responds with ``400 Bad Request``.
    """

    error_label: ClassVar[str] = "dependency error"


class SAMBrokerPermissionError(SAMBrokerError):
    """
    Raised if the user doesn't have permission to execute the command on the resource.

    The cli api responds with ``403 Forbidden``.
    """

    error_label: ClassVar[str] = "permission error"


class SAMBrokerInternalError(SAMBrokerError):
    """
    Raised if a command fails because of a defect or an unexpected state of the platform.

    It isn't an error of the user. The cli api responds with ``500 Internal Server Error``.
    """

    error_label: ClassVar[str] = "internal error"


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
