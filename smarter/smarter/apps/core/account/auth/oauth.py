"""
Whether the web console offers sign-in with Google and GitHub.

A platform supports a provider only if an operator has set it up, so the sign-in page must not show a button that can't
work. :func:`google_oauth_enabled` and :func:`github_oauth_enabled` decide it, for the sign-in page and the console's
session api.

A provider is offered if all of these conditions are met:

- The ``ENABLE_OAUTH2`` waffle switch is active.
- The provider's key and secret are set in ``smarter_settings``.
- ``settings.AUTHENTICATION_BACKENDS`` contains one of the provider's backends. See
  https://docs.djangoproject.com/en/6.0/topics/auth/customizing/.

If the credentials are set but no backend is, a warning is logged, because that is probably a configuration error.
"""

from django.conf import settings
from pydantic import SecretStr

from smarter.common.conf import smarter_settings
from smarter.common.conf.env import is_missing_value
from smarter.lib import logging
from smarter.lib.django import waffle

logger = logging.getSmarterLogger(
    __name__, any_switches=[waffle.SmarterWaffleSwitches.ACCOUNT_LOGGING, waffle.SmarterWaffleSwitches.VIEW_LOGGING]
)

GOOGLE_OAUTH_BACKENDS = [
    "social_core.backends.google.GoogleOAuth2",
    "smarter.apps.core.account.auth.multitenant.GoogleOAuth2Multitenant",
]
"""The authentication backends for sign-in with Google: the standard one, and that of a hosted platform."""

GITHUB_OAUTH_BACKENDS = [
    "social_core.backends.github.GithubOAuth2",
    "smarter.apps.core.account.auth.multitenant.GithubOAuth2Multitenant",
]
"""The authentication backends for sign-in with GitHub: the standard one, and that of a hosted platform."""


def is_credential_set(credential: SecretStr) -> bool:
    """
    Return whether an OAuth key or secret in ``smarter_settings`` has a value.

    :param credential: The key or secret.
    :returns: False if it is empty, or is the settings' placeholder for a missing value.
    """
    value = credential.get_secret_value()
    if is_missing_value(value):
        return False
    return True


def oauth_provider_enabled(provider: str, key: SecretStr, secret: SecretStr, backends: list[str]) -> bool:
    """
    Return whether the console offers sign-in with an OAuth provider.

    If it doesn't, the reason is logged.

    :param provider: The provider's name, for the log, e.g. ``Google``.
    :param key: The provider's client key.
    :param secret: The provider's client secret.
    :param backends: The authentication backends for sign-in with the provider.
    :returns: True if the switch is active, the key and secret are set, and a backend is configured.
    """
    if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_OAUTH2):
        logger.debug(
            "%s: the %s switch is not active.",
            provider,
            waffle.SmarterWaffleSwitches.ENABLE_OAUTH2,
        )
        return False
    if not is_credential_set(key):
        logger.debug("%s: the key is not set.", provider)
        return False
    if not is_credential_set(secret):
        logger.debug("%s: the secret is not set.", provider)
        return False
    for backend in backends:
        if backend in settings.AUTHENTICATION_BACKENDS:
            return True
    logger.warning(
        "%s credentials are set, but settings.AUTHENTICATION_BACKENDS has none of " "its backends: %s",
        provider,
        backends,
    )
    return False


def google_oauth_enabled() -> bool:
    """
    Return whether the console offers sign-in with Google.

    :returns: True if the switch is active, the Google key and secret are set, and a Google backend is configured.
    """
    return oauth_provider_enabled(
        "Google",
        smarter_settings.subsystem_social_auth_google_oauth2_key,
        smarter_settings.subsystem_social_auth_google_oauth2_secret,
        GOOGLE_OAUTH_BACKENDS,
    )


def github_oauth_enabled() -> bool:
    """
    Return whether the console offers sign-in with GitHub.

    :returns: True if the switch is active, the GitHub key and secret are set, and a GitHub backend is configured.
    """
    return oauth_provider_enabled(
        "GitHub",
        smarter_settings.subsystem_social_auth_github_key,
        smarter_settings.subsystem_social_auth_github_secret,
        GITHUB_OAUTH_BACKENDS,
    )
