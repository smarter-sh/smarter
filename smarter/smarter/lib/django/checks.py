"""
System checks for Smarter's subclasses of Django's security middleware.

Django's deployment checks (``manage.py check --deploy``) search ``MIDDLEWARE`` for the dotted paths of Django's own
classes. Smarter installs subclasses instead:
:class:`~smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware` and
:class:`~smarter.apps.core.account.middleware.csrf.SmarterCsrfViewMiddleware`. Django therefore reports its classes as
missing (``security.W001`` and ``security.W003``, which ``SILENCED_SYSTEM_CHECKS`` silences), and skips the checks of
the related settings, e.g. ``SECURE_HSTS_SECONDS`` and ``CSRF_COOKIE_SECURE``.

:func:`check_security_middleware_subclasses` runs the skipped checks if a subclass is installed, and returns a warning
if neither the class nor a subclass is.
"""

from typing import Any, Callable, Optional

from django.conf import settings
from django.core.checks import CheckMessage, Tags, register
from django.core.checks import Warning as CheckWarning
from django.core.checks.security import base as security_checks
from django.core.checks.security import csrf as csrf_checks
from django.test.utils import override_settings
from django.utils.module_loading import import_string

SmarterCheckFunction = Callable[..., list[CheckMessage]]
"""The type of a Django system check, which receives ``app_configs`` and keyword arguments, and returns a list of messages."""

SECURITY_MIDDLEWARE = "django.middleware.security.SecurityMiddleware"
"""The dotted path of Django's security middleware."""

CSRF_MIDDLEWARE = "django.middleware.csrf.CsrfViewMiddleware"
"""The dotted path of Django's CSRF middleware."""

GATED_CHECKS: dict[str, tuple[str, tuple[SmarterCheckFunction, ...]]] = {
    SECURITY_MIDDLEWARE: (
        "smarter.W001",
        (
            security_checks.check_sts,
            security_checks.check_sts_include_subdomains,
            security_checks.check_sts_preload,
            security_checks.check_content_type_nosniff,
            security_checks.check_ssl_redirect,
            security_checks.check_referrer_policy,
            security_checks.check_cross_origin_opener_policy,
        ),
    ),
    CSRF_MIDDLEWARE: (
        "smarter.W002",
        (csrf_checks.check_csrf_cookie_secure,),
    ),
}
"""
The checks that Django runs only if one of its own middleware classes is installed.

Maps the dotted path of each class to the id of the warning for a missing middleware, and to the checks.
"""


def middleware_subclass(base_path: str) -> Optional[str]:
    """
    Return the first entry of ``MIDDLEWARE`` that is a given class or a subclass of it.

    .. code-block:: python

        middleware_subclass("django.middleware.csrf.CsrfViewMiddleware")
        # "smarter.apps.core.account.middleware.csrf.SmarterCsrfViewMiddleware"

    :param base_path: The dotted path of the middleware class.
    :returns: The dotted path of the entry, or None if there is no such entry.
    """
    base_class = import_string(base_path)
    for path in settings.MIDDLEWARE:
        middleware_class = import_string(path)
        if isinstance(middleware_class, type) and issubclass(middleware_class, base_class):
            return path
    return None


@register(Tags.security, deploy=True)
def check_security_middleware_subclasses(app_configs: Any = None, **kwargs: Any) -> list[CheckMessage]:
    """
    Run the deployment checks that Django skips because Smarter installs subclasses of its security middleware.

    If a subclass is installed, Django's checks run with the path of Django's class temporarily appended to
    ``MIDDLEWARE``, and their messages are returned, e.g. ``security.W004`` if ``SECURE_HSTS_SECONDS`` isn't set. If
    Django's class itself is installed, Django has already run the checks, and they are skipped here. If neither is
    installed, the result contains a warning: ``smarter.W001`` for the security middleware or ``smarter.W002`` for the
    CSRF middleware.

    :param app_configs: The app configurations to check, or None for all of them.
    :param kwargs: Additional keyword arguments for Django's checks.
    :returns: The messages of the checks.
    """
    messages: list[CheckMessage] = []
    for django_path, (warning_id, checks) in GATED_CHECKS.items():
        if django_path in settings.MIDDLEWARE:
            continue
        subclass = middleware_subclass(django_path)
        if subclass is None:
            messages.append(
                CheckWarning(
                    f"MIDDLEWARE has neither {django_path} nor a subclass of it.",
                    hint="Smarter installs its own subclass. See the MIDDLEWARE setting.",
                    id=warning_id,
                )
            )
            continue
        with override_settings(MIDDLEWARE=[*settings.MIDDLEWARE, django_path]):
            for check in checks:
                messages.extend(check(app_configs, **kwargs))
    return messages
