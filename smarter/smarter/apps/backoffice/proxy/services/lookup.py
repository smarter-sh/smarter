"""
Find the Proxies that a caller may use.

:func:`resolve_proxy` finds the one that a caller means by its name, and :func:`proxies_for` lists them all.
"""

from django.db import models

from smarter.apps.backoffice.proxy.exceptions import ProxyNotFoundError
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.core.account.hierarchy.sharing import resolve_by_name
from smarter.apps.core.account.models import UserProfile


def resolve_proxy(name: str, user_profile: UserProfile) -> Proxy:
    """
    Return the Proxy that a caller means by a name: the nearest that the caller may read.

    It is their own, or else their account's, or else that of the nearest account that shares with theirs, ending with
    the built-in ones, which the Smarter admin owns. Ties go to the most recently updated. See
    :func:`smarter.apps.core.account.hierarchy.sharing.resolve_by_name`.

    :param name: The Proxy's name.
    :param user_profile: The caller.
    :returns: The Proxy.
    :raises ProxyNotFoundError: If the caller may read no Proxy of that name.
    """
    queryset = Proxy.objects.select_related(  # type: ignore[attr-defined]
        "provider",
        "provider__api_key",
        "api_key_secret",
        "user_profile__user",
        "user_profile__account",
    )
    try:
        retval = resolve_by_name(queryset, name, user_profile)
    except Proxy.DoesNotExist as e:
        raise ProxyNotFoundError(f"Proxy {name} does not exist, or is not shared with you.") from e
    return retval


def proxies_for(user_profile: UserProfile) -> models.QuerySet[Proxy]:
    """
    Return the Proxies that a caller may read.

    :param user_profile: The caller.
    :returns: The Proxies, with their Providers and custom domains.
    """
    return Proxy.objects.with_read_permission_for(user_profile.user).select_related("provider", "custom_domain")  # type: ignore[attr-defined]


__all__ = ["proxies_for", "resolve_proxy"]
