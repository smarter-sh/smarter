"""
Allowed hosts: how Django accepts requests to the hosts of verified custom domains.

Django answers ``400`` to a request whose host is not in the ``ALLOWED_HOSTS`` setting. The check runs before any of
Smarter's own middleware, because the first middleware, that of django-hosts, calls ``request.get_host()``. The hosts
of the resources that serve on a custom domain, such as a Proxy's ``openai.llm.example.com`` or an LLMClient's
``support.example.com``, change whenever a domain is verified, so a fixed setting cannot list them.

**How it works**

The settings assign a :class:`SmarterAllowedHosts` to ``ALLOWED_HOSTS``. Django iterates it for each request, and
receives the platform's own hosts, followed by the patterns that :func:`verified_custom_domain_patterns` returns. For
example, once ``llm.example.com`` is verified, the pattern ``.llm.example.com`` accepts ``openai.llm.example.com``.

**Security**

A pattern accepts every host under a verified domain, whether or not a resource serves on it.
:class:`~smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware` then rejects the hosts that
no resource serves.

The settings import this module before Django's apps are loaded, so it imports the CustomDomain model only when a
request needs it.
"""

from collections.abc import Iterator

from django.apps import apps

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.CUSTOM_DOMAIN_LOGGING])


def verified_custom_domain_patterns() -> list[str]:
    """
    Return the ``ALLOWED_HOSTS`` patterns of the verified custom domains.

    A pattern begins with a dot, e.g. ``.example.com``, and matches the domain and every host under it. An error is
    logged as a warning rather than raised, because an exception here would fail every request to the platform.

    :returns: The patterns, e.g. ``[".llm.example.com"]``. The list is empty before the apps are ready, or if the
        domains cannot be read, e.g. because the database has not been migrated.
    """
    if not apps.ready:
        return []
    # pylint: disable=import-outside-toplevel
    from .models import get_cached_verified_domains

    try:
        domains = get_cached_verified_domains()
    # pylint: disable=broad-exception-caught
    except Exception as e:
        logger.warning("could not read the verified custom domains: %s", e)
        return []
    patterns = []
    for domain in domains:
        patterns.append(f".{domain}")
    return patterns


class SmarterAllowedHosts(list):
    """
    The value of Django's ``ALLOWED_HOSTS`` setting, which includes the hosts of verified custom domains.

    The settings create one instance, from the platform's own hosts. Django iterates it to validate the host of each
    request, and the iteration also yields the pattern of each verified custom domain, which is read from the cache.

    Only iteration includes the custom domains. Every other operation of the list, such as ``len()`` or indexing,
    covers the platform's own hosts alone.
    """

    def __iter__(self) -> Iterator[str]:
        """
        Yield the configured hosts, followed by the patterns of the verified custom domains.

        The domains are determined at every iteration, so that a newly verified domain is accepted without a restart.

        :returns: An iterator of host patterns, in the syntax of Django's ``ALLOWED_HOSTS``.
        """
        yield from super().__iter__()
        yield from verified_custom_domain_patterns()


__all__ = ["SmarterAllowedHosts", "verified_custom_domain_patterns"]
