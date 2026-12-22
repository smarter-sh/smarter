"""
Django system checks of the platform's plumbing.

- ``smarter.E002``: a platform service has no provider, because no app's AppConfig provides it
  (:mod:`smarter.apps.core.platform.services`). The core app that calls it fails when it does.
"""

from typing import Any

from django.core.checks import CheckMessage, register
from django.core.checks import Error as CheckError

from smarter.apps.core.platform.services import missing_services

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
    :returns: The errors.
    """
    return missing_service_errors()


__all__ = ["MISSING_SERVICE_ID", "check_platform_services", "missing_service_errors"]
