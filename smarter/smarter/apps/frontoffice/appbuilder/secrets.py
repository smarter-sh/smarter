"""
The Secrets of a person's app, whose values go from the person to Smarter and nowhere else (ADR-052).

App Builder's LLM asks for a Secret by its name. The page shows the person a form for it, and the form's api saves the
value here, encrypted, in a Secret of the person's. Nothing here logs a value, returns one, or puts one in an error.
"""

from collections.abc import Iterable
from typing import Optional

from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.secret.models import Secret
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import AppProject, AppSecret

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])


def saved_names(user_profile: UserProfile, names: Iterable[str]) -> set[str]:
    """
    Return which of these Secrets a person has.

    :param user_profile: The person.
    :param names: The Secrets' names.
    :returns: The names of those that exist.
    """
    secrets = Secret.objects.filter(user_profile=user_profile, name__in=list(names))
    return set(secrets.values_list("name", flat=True))


def save_secret(project: AppProject, name: str, value: str) -> Optional[AppSecret]:
    """
    Save the value of a Secret that a project's app needs, in a Secret of the person's, encrypted.

    :param project: The person's project.
    :param name: The Secret's name.
    :param value: Its value. White space around it, which copying a key often adds, is left out.
    :returns: The project's record of the Secret, or None if App Builder never asked for a Secret of that name: the page
        saves no other.
    :raises SmarterValueError: If the value is empty.
    """
    requested = AppSecret.objects.filter(project=project, name=name).first()
    if requested is None:
        return None
    secret = Secret.objects.filter(user_profile=project.user_profile, name=name).first()
    if secret is None:
        secret = Secret(user_profile=project.user_profile, name=name, description=requested.description)
    secret.encrypted_value = Secret.encrypt(value.strip())
    # the expiry was the old value's.
    secret.expires_at = None
    secret.save()
    logger.info("project %s: saved Secret id %s", project.pk, secret.pk)
    return requested


__all__ = ["save_secret", "saved_names"]
