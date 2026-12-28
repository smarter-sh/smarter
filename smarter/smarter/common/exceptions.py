"""
The exceptions that are shared by all parts of the platform.

:class:`SmarterException` is the common base class of the exceptions that describe an error of the platform, so that a
caller can distinguish an error that Smarter detected from a defect or an error in a library. The other classes in this
module are general. An app or library with more specific errors defines its own subclasses, e.g.
:class:`smarter.lib.manifest.exceptions.SAMValidationError`.

.. code-block:: python

    from smarter.common.exceptions import SmarterException, SmarterValueError

    try:
        raise SmarterValueError("The port must be a positive integer.")
    except SmarterException as e:
        print(e)  # Smarter Value Error: The port must be a positive integer.

The message of an exception is logged, and can be returned to the client of the api. It must therefore not contain
secrets or personal data.
"""

import re

from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


class SmarterException(Exception):
    """
    The base class of the exceptions that describe an error of the platform.

    The string representation begins with a readable form of the class name, so that the message states what kind of
    error occurred even if the class isn't shown, e.g. in a response of the api.

    Creating an exception logs its message at the DEBUG level only, because many exceptions are expected, and the caller
    handles them. The code that handles an exception logs it at the appropriate level.

    :param message: The error message. It must not contain secrets or personal data.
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
        Return the label of the class and the message.

        :returns: ``"<label>: <message>"``, e.g. ``Smarter Value Error: The port is invalid.`` If the label already
            contains the message, as in the exceptions of the manifest brokers, only the label is returned.
        """
        label = self.get_formatted_err_message
        if self.message and self.message in label:
            return label
        return label + ": " + self.message

    @property
    def get_formatted_err_message(self):
        """
        The label that precedes the message: the name of the class, split into words.

        Acronyms remain intact, e.g. ``SAM Broker Error`` for ``SAMBrokerError``. Subclasses can override this property
        to provide a more specific label.
        """
        words = re.findall(r"(?:[A-Z]{2,}(?=[A-Z][a-z]|[0-9]|$))|(?:[A-Z][a-z]+)", type(self).__name__)
        return " ".join(word for word in words)


class SmarterConfigurationError(SmarterException):
    """
    Raised when a setting is missing or invalid.

    The settings of :mod:`smarter.common.conf` raise it while they are loaded, so an invalid configuration prevents the
    process from starting instead of causing errors later. The operator must correct the configuration.
    """


class SmarterValueError(SmarterException):
    """
    Raised when an argument or a field has a value that isn't permitted.

    It is the most frequent exception of the platform. The validators of
    :class:`~smarter.lib.django.validators.SmarterValidator` raise it, as does
    :meth:`TimestampedModel.save() <smarter.lib.django.models.timestamped_model.TimestampedModel.save>` for an invalid
    model instance. It isn't a subclass of Python's ``ValueError``, so ``except ValueError`` doesn't catch it.
    """


class SmarterInvalidApiKeyError(SmarterException):
    """
    Raised when an API key isn't valid.

    The cli api responds to it with ``403 Forbidden``. No code in the platform currently raises it.
    """


class SmarterIlligalInvocationError(SmarterException):
    """
    Raised when a method is called in the wrong state or order.

    For example, the harness raises it if the second response of a prompt is processed before one was received. It
    indicates a defect in the calling code, and not an error of the user.
    """


class SmarterBusinessRuleViolationError(SmarterException):
    """
    Raised when an operation is technically possible, but a rule of the platform prohibits it.

    For example, an API key must belong to a user of the Account in which it acts.
    """
