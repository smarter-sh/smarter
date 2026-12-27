"""
The exceptions of the customdomain app: the reasons for which work on a domain cannot be completed.

Registering and verifying a domain depends on things outside Smarter. Another account may already have the domain,
somebody may have deleted its DNS zone in the cloud provider's console, or the CustomDomain itself may be gone by the
time that a task runs. The app's Celery tasks raise a different exception for each case, so that the log says what
happened.

**What it provides**

- :class:`CustomDomainExistsError`: another account has the domain. Raised during registration.
- :class:`CustomDomainTaskError`: the domain's DNS zone does not exist. Raised during verification.
- :class:`CustomDomainNotFoundError`: the CustomDomain does not exist. Raised when a DNS record is created.
- :class:`SmarterCustomDomainException`: the base class of the three, for a caller that handles them alike.

**Who sees them**

The tasks run in a Celery worker, which retries a task after any exception, and logs it. The user who started the work
doesn't receive the exception. For example, ``smarter deploy`` answers that the domain is being registered before the
task runs, so if another account has the domain, the user only sees that ``status.verificationStatus`` remains ``Not
Verified``. The reason is in the worker's log. ``manage.py register_custom_domain`` runs the task synchronously, and
therefore shows it.

A domain that isn't delegated in time is not an exception, but an expected result. The task sets the status to Failed,
and emails the reason to the account's contacts.

An invalid command of the CLI, such as changing the name of a registered domain, raises
:class:`~smarter.apps.core.customdomain.manifest.brokers.custom_domain.SAMCustomDomainBrokerError` instead, and the
client receives it.
"""

from smarter.common.exceptions import SmarterException


class SmarterCustomDomainException(SmarterException):
    """
    Base class of the exceptions that the customdomain app's tasks raise.

    The app raises only its subclasses. Catch this class to handle any failure of a custom domain task. In a Celery
    worker, each of them causes the task to be retried, because the tasks set ``autoretry_for=(Exception,)``.
    """


class CustomDomainNotFoundError(SmarterCustomDomainException):
    """
    Raised when a task is given the id of a CustomDomain that does not exist.

    :func:`~smarter.apps.core.customdomain.tasks.create_custom_domain_dns_record.create_custom_domain_dns_record`
    raises it, for example because the domain was deleted after the task was queued.
    """


class CustomDomainExistsError(SmarterCustomDomainException):
    """
    Raised when an account registers a domain that another account has already claimed.

    :func:`~smarter.apps.core.customdomain.tasks.register_custom_domain.register_custom_domain` raises it before it
    creates a DNS zone. A CustomDomain in the caller's own account is not a conflict: it is the one that the task
    registers.
    """


class CustomDomainTaskError(SmarterCustomDomainException):
    """
    Raised when a custom domain cannot be verified because its DNS zone does not exist.

    :func:`~smarter.apps.core.customdomain.tasks.verify_custom_domain.verify_custom_domain` raises it if the cloud
    provider has no zone with the id that the CustomDomain stores, for example because the zone was deleted outside
    Smarter.
    """


__all__ = [
    "CustomDomainExistsError",
    "CustomDomainNotFoundError",
    "CustomDomainTaskError",
    "SmarterCustomDomainException",
]
