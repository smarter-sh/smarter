"""Base classes of Smarter's exceptions."""

import re

from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


class SmarterException(Exception):
    """
    Base class of Smarter's exceptions.

    Creating an exception logs its message at DEBUG only, because many exceptions are expected and handled by the
    caller. The code that handles an exception logs it at the appropriate level. Because the message is logged, it must
    not contain secrets or personal data.

    :param message: The error message.
    """

    def __init__(self, message: str = ""):
        self.message = message
        logger.debug(
            "%s: %s",
            self.get_formatted_err_message,
            self.message,
        )
        super().__init__(self.message)

    def __str__(self) -> str:
        """
        Return the label and the message.

        :returns: ``"<label>: <message>"``, or only the label if it already contains the message, as in the errors of
            the manifest brokers.
        """
        label = self.get_formatted_err_message
        if self.message and self.message in label:
            return label
        return label + ": " + self.message

    @property
    def get_formatted_err_message(self):
        """The label of the error: the name of its class, split into words."""
        words = re.findall(r"(?:[A-Z]{2,}(?=[A-Z][a-z]|[0-9]|$))|(?:[A-Z][a-z]+)", type(self).__name__)
        return " ".join(word for word in words)


class SmarterConfigurationError(SmarterException):
    """Raised when the platform's configuration is invalid."""


class SmarterValueError(SmarterException):
    """Raised when a value is invalid."""


class SmarterInvalidApiKeyError(SmarterException):
    """Raised when an api key is invalid."""


class SmarterIlligalInvocationError(SmarterException):
    """Raised when a service is called in a way that isn't permitted."""


class SmarterBusinessRuleViolationError(SmarterException):
    """Raised when an operation violates a business rule."""
