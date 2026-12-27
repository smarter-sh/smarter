"""
The database tables of custom domains.

- :mod:`~smarter.apps.core.customdomain.models.custom_domain` defines :class:`CustomDomain`, a domain that an account
  delegates to Smarter, and the cached list of the verified ones.
- :mod:`~smarter.apps.core.customdomain.models.custom_domain_dns` defines :class:`CustomDomainDNS`, a DNS record in
  the zone of a custom domain.

All other code imports the models from this package, rather than from the modules.
"""

from .custom_domain import (
    CustomDomain,
    custom_domain_name,
    get_cached_verified_domains,
)
from .custom_domain_dns import CustomDomainDNS

__all__ = [
    "CustomDomain",
    "CustomDomainDNS",
    "custom_domain_name",
    "get_cached_verified_domains",
]
