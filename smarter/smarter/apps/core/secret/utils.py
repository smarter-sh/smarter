"""Secret Utilities."""

from typing import TYPE_CHECKING, Optional, Union

from smarter.apps.core.account.models import UserProfile
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging

from .models import Secret

if TYPE_CHECKING:
    from django.contrib.auth.models import AnonymousUser, User

logger = logging.getSmarterLogger(__name__)


def resolve_secret(name: str, user_profile: UserProfile) -> Optional[Secret]:
    """
    The Secret that a resource's owner means by ``name``, when the resource sends it to a url of its owner's choosing.

    Their own Secret, else one of their own account's that they may manage: an account's administrators and staff may
    name the account's Secrets, other users only their own. Unlike other references, a Secret is never resolved through
    the account tree (:func:`smarter.apps.core.account.hierarchy.sharing.resolve_by_name`), and never in another account, not
    even for a superuser, who manages them all: a resource could otherwise send another account's credential, e.g. the
    platform's provider api keys, to a url of its owner's choosing. It is the narrower of the resolvers'
    scopes, local and enclosing only (:doc:`ADR-043 </adr/043-name-resolution>`, rule 6). See
    :class:`smarter.apps.core.secret.models.SecretQuerySet`.

    :param name: The Secret's name.
    :param user_profile: The profile that owns the resource that names it.
    :returns: The Secret, or ``None`` if the profile may use none of that name. Ties go to the most recently updated.
    :rtype: Optional[Secret]
    """
    own = Secret.objects.filter(name=name, user_profile=user_profile).first()
    if own is not None:
        return own
    same_account = Secret.objects.filter(name=name, user_profile__account_id=user_profile.account_id)  # type: ignore[attr-defined]
    manageable = same_account.with_read_permission_for(user_profile.user)  # type: ignore[attr-defined]
    retval: Optional[Secret] = manageable.order_by("-updated_at").first()
    return retval


def usable_secret(name: str, user: Union["User", "AnonymousUser", None]) -> Optional[Secret]:
    """
    Return the Secret of that name that a user may use, e.g. to call an api whose url Smarter fixes.

    The user may use a Secret of their own account, or of the platform account, e.g. the api keys that every
    account's copy of the example plugins shares. Smarter fixes the api that receives the value, and never returns it
    to the user. See :meth:`smarter.apps.core.secret.models.SecretQuerySet.with_use_permission_for`.

    :param name: The Secret's name.
    :param user: The user, or None, who may use no Secret. An anonymous user may use none either.
    :returns: The Secret, or ``None`` if there is none of that name that the user may use.
    """
    if user is None or not user.is_authenticated:
        return None
    queryset = Secret.objects.filter(name=name).with_use_permission_for(user)  # type: ignore[attr-defined]
    secret = queryset.first()
    if not isinstance(secret, Secret):
        return None
    return secret


def usable_secret_value(name: str, user: Union["User", "AnonymousUser", None]) -> Optional[str]:
    """
    Return the value of the Secret of that name that a user may use, as :func:`usable_secret` finds it.

    A Secret that can't be decrypted is logged at ERROR, by its name: its value is never logged.

    :param name: The Secret's name.
    :param user: The user, or None, who may use no Secret. An anonymous user may use none either.
    :returns: The value, or ``None`` if the Secret is missing, the user may not use it, it is empty, or it can't be
        decrypted.
    """
    secret = usable_secret(name, user)
    if secret is None:
        return None
    try:
        value = secret.get_secret()
    except SmarterValueError as e:
        logger.error("the Secret %s could not be read: %s", name, e)
        return None
    if not value:
        return None
    return value


__all__ = ["resolve_secret", "usable_secret", "usable_secret_value"]
