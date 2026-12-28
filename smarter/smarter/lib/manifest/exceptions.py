"""
The exceptions for errors in Smarter manifests.

They describe errors that the user can correct, e.g. a manifest that isn't valid YAML, or that lacks a required field.
The api therefore returns their messages to the user. The exceptions of the brokers, which execute commands for a
manifest, are subclasses of :class:`SAMException` too, see :mod:`smarter.lib.manifest.broker.error_classes`.
"""

import re

from smarter.common.exceptions import SmarterException


class SAMException(SmarterException):
    """
    The base class of the exceptions about manifests.

    SAM stands for Smarter Application Manifest.

    Catch this class to handle an invalid manifest as well as a failed broker command.
    """

    @property
    def get_formatted_err_message(self) -> str:
        """
        The label that precedes the message, which is the name of the class in words.

        :returns: The label, e.g. ``Smarter API Manifest validation error`` for :class:`SAMValidationError`.
        """
        name = self.__class__.__name__
        name = name.replace("SAM", "Smarter API Manifest ")
        words = re.findall("[A-Z][^A-Z]*", name)
        retval = " ".join(str(word).lower() for word in words)
        retval = retval.replace("smarter  a p i  manifest", "Smarter API Manifest")
        retval = retval.replace("  ", " ")
        return retval


class SAMBadRequestError(SAMException):
    """
    Raised if a request to the api is invalid, although its manifest, if any, is not the cause.

    An example is a missing parameter. The api responds with ``400 Bad Request``.
    """


class SAMValidationError(SAMException):
    """
    Raised if a manifest is not valid YAML or JSON, or if one of its fields is missing or has an invalid value.

    The message names the field or the line, so that the user can correct the manifest. The api responds with
    ``400 Bad Request``.
    """
