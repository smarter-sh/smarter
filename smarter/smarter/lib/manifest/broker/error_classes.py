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
    Base exception of the SAM brokers.

    :param message: The description of the error.
    :param thing: The kind of resource, e.g. ``Plugin``.
    :param command: The cli command, e.g. ``describe``.
    :param stack_trace: The stack trace, if any.
    """

    error_label: ClassVar[str] = "unidentified error"
    """The type of error, which is part of :attr:`get_formatted_err_message`."""

    thing: Optional[Union[SmarterJournalThings, str]] = None
    command: Optional[SmarterJournalCliCommands] = None
    stack_trace: Optional[str] = None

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
    """Raised if a command would modify a read-only resource."""

    error_label: ClassVar[str] = "read-only error"


class SAMBrokerNotImplementedError(SAMBrokerError):
    """Raised if the broker doesn't implement the command."""

    error_label: ClassVar[str] = "not implemented error"


class SAMBrokerNotReadyError(SAMBrokerError):
    """Raised if the resource, or the broker itself, isn't ready for the command."""

    error_label: ClassVar[str] = "not ready error"


class SAMBrokerNotFoundError(SAMBrokerError):
    """Raised if the resource doesn't exist."""

    error_label: ClassVar[str] = "not found error"


class SAMBrokerDependenciesError(SAMBrokerError):
    """Raised if a resource can't be deleted because other resources depend on it."""

    error_label: ClassVar[str] = "dependency error"


class SAMBrokerPermissionError(SAMBrokerError):
    """Raised if the user doesn't have permission to execute the command."""

    error_label: ClassVar[str] = "permission error"


class SAMBrokerInternalError(SAMBrokerError):
    """Raised if the command fails because of an internal error."""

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
