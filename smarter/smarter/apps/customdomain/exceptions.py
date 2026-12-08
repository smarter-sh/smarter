"""CustomDomain exceptions."""

from smarter.common.exceptions import SmarterException


class SmarterCustomDomainException(SmarterException):
    """Base class for all customdomain exceptions."""


class CustomDomainNotFoundError(SmarterCustomDomainException):
    """Raised when a custom domain is not found."""


class CustomDomainExistsError(SmarterCustomDomainException):
    """Raised when a custom domain already exists, e.g. in another account."""


class CustomDomainTaskError(SmarterCustomDomainException):
    """Raised when a customdomain Celery task cannot continue, e.g. when a domain's DNS zone does not exist."""


__all__ = [
    "CustomDomainExistsError",
    "CustomDomainNotFoundError",
    "CustomDomainTaskError",
    "SmarterCustomDomainException",
]
