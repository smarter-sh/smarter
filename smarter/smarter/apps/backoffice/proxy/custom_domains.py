"""
The rules of a Proxy's custom domain, which every way of setting it applies.

A Proxy may be served on a :class:`~smarter.apps.core.customdomain.models.CustomDomain` too, at its custom host,
``<name>.<domain>``. Its manifest sets it with ``spec.customDomain`` (see
:class:`~smarter.apps.backoffice.proxy.manifest.brokers.proxy.SAMProxyBroker`), and the web console's Proxy detail sets it
with :mod:`smarter.apps.backoffice.proxy.api.web.custom_domain`. Both apply the same two rules, here:

- the CustomDomain must belong to the user's account, so that a Proxy can't be served on another account's domain
  (:func:`resolve_custom_domain`, and :func:`available_custom_domains`, which lists them);
- no other Proxy, and no LLMClient, may have the same custom host (:func:`check_custom_host_is_free`).

Saving the Proxy then serves it on its custom host, or stops serving it on the old one: see
:func:`smarter.apps.backoffice.proxy.receivers.serve_proxy_on_its_custom_host`.
"""

from typing import Optional

from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.customdomain.models import CustomDomain


class ProxyCustomDomainError(ValueError):
    """A custom domain that a Proxy may not have: one of another account, or whose host another resource has."""


class ProxyCustomDomainNotFoundError(ProxyCustomDomainError):
    """A custom domain that isn't in the user's account."""


def resolve_custom_domain(name: Optional[str], user_profile: UserProfile) -> Optional[CustomDomain]:
    """
    The CustomDomain of a name: the user's own, else their account's newest; or None for no name.

    :param name: The CustomDomain's name, or empty for none.
    :param user_profile: The user who sets it.
    :returns: The CustomDomain, or None.
    :raises ProxyCustomDomainNotFoundError: if the account has no CustomDomain of that name.
    """
    if not name:
        return None
    custom_domain = CustomDomain.objects.filter(name=name, user_profile=user_profile).first()
    if custom_domain is None:
        accounts_domains = CustomDomain.objects.filter(name=name, user_profile__account=user_profile.account)
        # leave out other users' private CustomDomains.
        accounts_domains = CustomDomain.restrict_readable(accounts_domains, user_profile.user)
        custom_domain = accounts_domains.order_by("-updated_at").first()
    if custom_domain is None:
        raise ProxyCustomDomainNotFoundError(
            f"CustomDomain {name} not found in the account of {user_profile}. A Proxy may only use its own account's "
            "CustomDomains."
        )
    return custom_domain


def available_custom_domains(user_profile: UserProfile) -> list[CustomDomain]:
    """
    The CustomDomains that the user may give a Proxy, one per name, as :func:`resolve_custom_domain` resolves it.

    :param user_profile: The user who sets it.
    :returns: Their account's CustomDomains, by name: the user's own, else the account's newest of that name.
    """
    accounts_domains = CustomDomain.objects.filter(user_profile__account=user_profile.account)
    # leave out other users' private CustomDomains.
    accounts_domains = CustomDomain.restrict_readable(accounts_domains, user_profile.user)
    accounts_domains = accounts_domains.order_by("name", "-updated_at")
    by_name: dict[str, CustomDomain] = {}
    for custom_domain in accounts_domains:
        chosen = by_name.get(custom_domain.name)
        if chosen is None:
            by_name[custom_domain.name] = custom_domain
            continue
        is_users_own = custom_domain.user_profile_id == user_profile.pk  # type: ignore[attr-defined]
        chosen_is_users_own = chosen.user_profile_id == user_profile.pk  # type: ignore[attr-defined]
        if is_users_own and not chosen_is_users_own:
            by_name[custom_domain.name] = custom_domain
    return list(by_name.values())


def check_custom_host_is_free(proxy: Proxy) -> None:
    """
    Refuse a custom host that another Proxy, or an LLMClient, already has.

    A resource's custom host is ``<name>.<domain>``, with its name made RFC 1034 compliant, so two resources of the
    same name, e.g. ``my_proxy`` and ``my-proxy``, on the same domain would share a host.

    :param proxy: The Proxy, with its new custom domain, before it is saved.
    :raises ProxyCustomDomainError: if the host is taken.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.frontoffice.llmclient.models import LLMClient

    host = proxy.custom_host_name
    if not host:
        return
    label, _, _ = host.partition(".")
    other_proxies = Proxy.objects.filter(custom_domain=proxy.custom_domain)
    if proxy.pk:
        other_proxies = other_proxies.exclude(pk=proxy.pk)
    for other_proxy in other_proxies:
        if other_proxy.rfc1034_compliant_name == label:
            raise ProxyCustomDomainError(f"{host} is already the custom host of the Proxy {other_proxy.name}.")
    llmclients = LLMClient.objects.filter(custom_domain=proxy.custom_domain)
    for llmclient in llmclients:
        if llmclient.rfc1034_compliant_name == label:
            raise ProxyCustomDomainError(f"{host} is already the custom host of the LLMClient {llmclient.name}.")


__all__ = [
    "ProxyCustomDomainError",
    "ProxyCustomDomainNotFoundError",
    "available_custom_domains",
    "check_custom_host_is_free",
    "resolve_custom_domain",
]
