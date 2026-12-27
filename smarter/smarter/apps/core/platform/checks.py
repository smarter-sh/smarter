"""
The system check that every service of the platform is provided by an app.

The core apps call some functions of the higher apps through a registry (:mod:`smarter.apps.core.platform.services`),
because they can't import them. Python can't notice that such a function is missing until somebody needs it. An
administrator would find out when they try to delete a resource, for example. This check finds it when a developer runs
``manage.py check``, or starts the development server, which runs the same checks.

**What it provides**

- ``smarter.E002`` is the error for a service that no app provides. The remedy is to add the function to the
  ``services`` of the configuration of the app that has it.

**Where the rest is**

- The checks of the kinds of manifest and their feature flags are in :mod:`smarter.apps.core.platform.sam.checks`.
"""

from typing import Any

from django.core.checks import CheckMessage, register
from django.core.checks import Error as CheckError

from .services import missing_services

MISSING_SERVICE_ID = "smarter.E002"
"""The id of the error that a platform service has no provider."""


def missing_service_errors() -> list[CheckMessage]:
    """
    Report each platform service that no app provides.

    :returns: One error per service without a provider.
    """
    errors: list[CheckMessage] = []
    for name in missing_services():
        error = CheckError(
            f"The platform service {name} has no provider: no app provides it.",
            hint="Add it to the services of the AppConfig of the app that does it.",
            id=MISSING_SERVICE_ID,
        )
        errors.append(error)
    return errors


@register()
def check_platform_services(app_configs: Any = None, **kwargs: Any) -> list[CheckMessage]:
    """
    Report each platform service that no app provides.

    :param app_configs: The apps to check, or None for all of them. Ignored: the check is about the whole platform.
    :param kwargs: Django's other arguments, unused.
    :returns: The errors.
    """
    return missing_service_errors()


__all__ = ["MISSING_SERVICE_ID", "check_platform_services", "missing_service_errors"]
