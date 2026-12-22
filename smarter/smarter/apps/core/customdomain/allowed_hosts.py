"""
Django's ``ALLOWED_HOSTS``, with the hosts of the verified custom domains.

Django refuses a request whose host is not in ``ALLOWED_HOSTS``, with a 400, before any of Smarter's own
middleware sees it: django-hosts' middleware, the first, calls ``request.get_host()``. The hosts of the
resources that are served on a custom domain, e.g. a Proxy's ``openai.llm.example.com`` or an LLMClient's
``support.example.com``, change as custom domains are verified, so they can't be listed in the settings.
:class:`SmarterAllowedHosts` adds them: every host under a verified custom domain passes Django's check, and
:class:`~smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware` then accepts only the hosts
that a resource answers.

This module is imported by the settings, so it imports the CustomDomain model only once the apps are ready.
"""

from collections.abc import Iterator

from django.apps import apps

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.CUSTOM_DOMAIN_LOGGING])


def verified_custom_domain_patterns() -> list[str]:
    """
    The ``ALLOWED_HOSTS`` patterns of the verified custom domains: ``.<domain>``, which allows every host under it.

    :returns: The patterns, e.g. ``[".llm.example.com"]``, or an empty list before the apps are ready, or if
        the domains cannot be read, e.g. before the database is migrated.
    """
    if not apps.ready:
        return []
    # pylint: disable=import-outside-toplevel
    from smarter.apps.core.customdomain.models import get_cached_verified_domains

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
    The platform's allowed hosts, which the list holds, and, when it is iterated, those of the verified custom domains.

    Django iterates ``ALLOWED_HOSTS`` to validate a request's host, so each request reads the verified
    domains, from the cache. The list itself, e.g. its length, is only the platform's hosts.
    """

    def __iter__(self) -> Iterator[str]:
        yield from super().__iter__()
        yield from verified_custom_domain_patterns()


__all__ = ["SmarterAllowedHosts", "verified_custom_domain_patterns"]
