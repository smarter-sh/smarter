"""
Passwords and API keys: how a user gives an app its credentials without showing them to the LLM.

An app often needs a credential, such as the password of a clinic's database. A user who typed the password into the
chat would send it to the LLM's provider, and the password would remain in the conversation. App Builder's LLM therefore
asks for a Secret by its name, and the user enters the value in a form in the web console (ADR-052).

**How it works**

1. App Builder's LLM uses its ``smarter_app_request_secret`` tool, with a name such as ``clinic_db_password``, and a
   description that tells the user where to find the value. Smarter saves the name and the description as an
   :class:`~smarter.apps.frontoffice.appbuilder.models.AppSecret`.
2. The page of the project displays a form for the Secret.
3. The user enters the value, and :func:`save_secret` encrypts the value and saves it in a
   :class:`~smarter.apps.core.secret.models.Secret` that the user owns.
4. App Builder writes ``clinic_db_password``, the name, into the app's manifests. The platform reads the value when it
   needs the credential.

:func:`saved_names` returns which of the requested Secrets already have a value, so that App Builder and the page know
what is missing.

**Security**

``secrets.py`` never logs a value, never returns one, and never includes one in an error message. :func:`save_secret`
accepts only a Secret that App Builder requested for the project.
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
