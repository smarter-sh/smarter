"""
Name resolution: how Smarter finds the Secret that a resource's manifest names.

A manifest refers to a Secret by its name, and several users may each have a Secret of that name. Smarter must select
the right one, and must never let a user obtain the credential of another account. The deciding question is who
determines the URL that receives the credential.

**What it provides**

- :func:`resolve_secret`, for a resource whose **owner chooses the URL**, such as a Proxy or an MCPClient. The owner
  could direct the credential to a server of their own, and read it there. The function therefore returns only a
  Secret that the owner may read.
- :func:`usable_secret`, for a resource whose **URL Smarter fixes**, such as a WebsearchPlugin, which calls a known
  search service. The function may also return a shared Secret of the platform's account, because the user never sees
  the value.
- :func:`usable_secret_value`, which returns the decrypted value of the Secret that :func:`usable_secret` finds.

For example, the platform's account has a Secret named ``google_maps_api_key``, and Maria has none:

.. code-block:: python

    resolve_secret("google_maps_api_key", maria_profile)  # None
    usable_secret("google_maps_api_key", maria_profile.user)  # the platform's Secret, if it is shared

:class:`~smarter.apps.core.secret.models.SecretQuerySet` implements the two permissions. :doc:`ADR-043
</adr/043-name-resolution>` describes how Smarter resolves names in general.
"""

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
    Return the Secret that a resource's owner refers to by name, for a resource whose URL the owner chooses.

    The function looks for the owner's own Secret first, and then for one in the owner's account that the owner may
    manage. An account's administrators may therefore refer to the account's shared Secrets, and other users only to
    their own.

    Unlike other references, a Secret is never resolved through the account tree
    (:func:`smarter.apps.core.account.hierarchy.sharing.resolve_by_name`), and never in another account, not even for
    a superuser, who may manage every Secret. Otherwise, a resource could send another account's credential, e.g. the
    platform's provider API keys, to a URL of its owner's choosing. This is the narrower of the resolvers' scopes,
    local and enclosing only (:doc:`ADR-043 </adr/043-name-resolution>`, rule 6).

    :param name: The Secret's name.
    :param user_profile: The owner of the resource that refers to the Secret.
    :returns: The Secret, or None if the owner may use none of that name. If several of the account's Secrets match,
        the most recently updated one is returned.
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
    Return the Secret of a given name that a user's resource may use, for a resource whose URL Smarter fixes.

    The Secret may belong to the user, or be a shared one of the user's account or of the platform's account, e.g. the
    API keys that every account's copy of the example plugins shares. Never return its value to the user. See
    :meth:`~smarter.apps.core.secret.models.SecretQuerySet.with_use_permission_for`.

    :param name: The Secret's name.
    :param user: The user. None, or an anonymous user, may use no Secret.
    :returns: The Secret, or None if there is none of that name that the user may use.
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
    Return the decrypted value of the Secret that :func:`usable_secret` finds.

    A Secret that cannot be decrypted is logged at ERROR level, by its name and never with its value.

    :param name: The Secret's name.
    :param user: The user. None, or an anonymous user, may use no Secret.
    :returns: The value, or None if the user may use no Secret of that name, or the Secret is empty or cannot be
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
