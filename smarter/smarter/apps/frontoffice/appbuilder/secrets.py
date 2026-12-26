"""
Manage the Secrets of a user's app, whose values are sent only from the user to Smarter (ADR-052).

App Builder's LLM requests a Secret by name. The project page then displays a form for its value, and the form's API
calls this module to encrypt the value and save it in a Secret that the user owns. This module never logs a value,
returns one, or includes one in an error message.
"""

from collections.abc import Iterable
from typing import Optional

from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.secret.models import Secret

from .models import AppProject, AppSecret
from .signals import app_secret_saved


def saved_names(user_profile: UserProfile, names: Iterable[str]) -> set[str]:
    """
    Return which of the given Secrets a user already has.

    :param user_profile: The user.
    :param names: The names to look up.
    :returns: The names of the Secrets that exist.
    """
    secrets = Secret.objects.filter(user_profile=user_profile, name__in=list(names))
    return set(secrets.values_list("name", flat=True))


def save_secret(project: AppProject, name: str, value: str) -> Optional[AppSecret]:
    """
    Encrypt the value of a Secret that an app requires, and save it in a Secret that the project's owner owns.

    :param project: The project.
    :param name: The Secret's name.
    :param value: The value. Leading and trailing whitespace, which is often copied along with a key, is removed.
    :returns: The project's record of the Secret, or None if App Builder has not requested a Secret of this name, in
        which case nothing is saved.
    :raises SmarterValueError: If the value is empty.
    """
    requested = AppSecret.objects.filter(project=project, name=name).first()
    if requested is None:
        return None
    secret = Secret.objects.filter(user_profile=project.user_profile, name=name).first()
    if secret is None:
        secret = Secret(user_profile=project.user_profile, name=name, description=requested.description)
    secret.encrypted_value = Secret.encrypt(value.strip())
    # clear the expiry, which applied to the previous value.
    secret.expires_at = None
    secret.save()
    app_secret_saved.send(sender=save_secret, project_id=project.pk, secret_id=secret.pk)
    return requested


__all__ = ["save_secret", "saved_names"]
