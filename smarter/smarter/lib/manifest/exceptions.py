"""Exceptions for errors in Smarter manifests (SAM)."""

import re

from smarter.common.exceptions import SmarterException


class SAMException(SmarterException):
    """Base exception for errors in Smarter manifests."""

    @property
    def get_formatted_err_message(self) -> str:
        """The class name in words, e.g. ``Smarter API Manifest validation error`` for ``SAMValidationError``."""
        name = self.__class__.__name__
        name = name.replace("SAM", "Smarter API Manifest ")
        words = re.findall("[A-Z][^A-Z]*", name)
        retval = " ".join(str(word).lower() for word in words)
        retval = retval.replace("smarter  a p i  manifest", "Smarter API Manifest")
        retval = retval.replace("  ", " ")
        return retval


class SAMBadRequestError(SAMException):
    """Raised if a request that contains or concerns a manifest is invalid."""


class SAMValidationError(SAMException):
    """Raised if a manifest is invalid."""
