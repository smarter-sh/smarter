"""
The CustomDomainDNS model: Smarter's own copy of the DNS records that it creates in a custom domain's zone.

DNS records decide where the visitors of a domain go, and what the domain's owner has proven about it. The real ones
are in the domain's zone, at the DNS provider, where most users have no access. :class:`CustomDomainDNS` stores a copy
of a record, so that the domain's owner can read it in the web console or in the manifest's ``status.dnsRecords``, and
Smarter doesn't have to ask the provider each time.

**How it works**

:func:`~smarter.apps.core.customdomain.tasks.create_custom_domain_dns_record.create_custom_domain_dns_record` creates
the record in the zone, and then saves the copy. Creating the record for ``www.example.com`` a second time updates the
existing row, which the task finds by the custom domain, the record's name and its type.

**Limits**

- The table isn't a complete list of the zone. It contains only the records that this task created. The records that
  Smarter creates by other means are not in it: the A record of an LLMClient's custom host, which the LLMClient app
  creates when it deploys the LLMClient, and the TXT records of cert-manager's certificate challenges.
- A copy isn't updated if somebody changes the record at the DNS provider.
- Changing or deleting a row has no effect on DNS.
"""

from django.db import models

from smarter.lib import logging
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .custom_domain import CustomDomain

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.CUSTOM_DOMAIN_LOGGING])


class CustomDomainDNS(TimestampedModel):
    """
    Smarter's own copy of one DNS record that it created for a custom domain.

    DNS records are the entries of the internet's address book: they say which server answers for a name, or prove
    something about it. Once an organization has delegated a
    :class:`~smarter.apps.core.customdomain.models.CustomDomain` to Smarter, Smarter can create records in the
    domain's zone. For example, a ``CNAME`` record could send the visitors of ``docs.example.com`` to another host.

    A domain's zone also contains records that have no row here. The records that send visitors to an LLMClient or a
    Proxy are created when it is deployed, and cert-manager creates the ``TXT`` records for TLS certificates.

    The real record is in the domain's DNS zone, at the DNS provider. This row lets people see what Smarter created
    there without access to the provider's console. Creating, changing or deleting a row has no effect on DNS.

    :func:`~smarter.apps.core.customdomain.tasks.create_custom_domain_dns_record.create_custom_domain_dns_record`
    creates the record in the zone, and then saves the row. A custom domain has any number of records, and deleting
    the domain deletes its rows. An LLMClient can refer to one as its ``subdomain``.

    The rows are shown in the web console's Custom Domain list, in the ``status.dnsRecords`` of the domain's manifest,
    and, read-only, in the Django admin.

    **Fields**

    - ``custom_domain``: the domain whose zone contains the record.
    - ``record_name`` and ``record_type``: together, they identify the record within the zone.
    - ``record_value``: the record's value. The values of a record that has several are joined with commas.
    - ``record_ttl``: the time, in seconds, for which resolvers may cache the record.

    **Example**

    .. code-block:: python

        records = CustomDomainDNS.objects.filter(custom_domain=custom_domain).order_by("record_name")
        records[0].record_name  # "docs.example.com"
        records[0].record_type  # "CNAME"
    """

    class Meta:
        verbose_name_plural = "Custom Domain DNS"

    #: The CustomDomain that this DNS record is associated with.
    #: Example: CustomDomain(id=1, domain="example.com")
    custom_domain = models.ForeignKey(CustomDomain, on_delete=models.CASCADE)

    #: The name of the DNS record (e.g., "_acme-challenge.llmclient.example.com").
    #: Example: "_acme-challenge.llmclient.example.com"
    record_name = models.CharField(max_length=255)

    #: The type of DNS record (e.g., "A", "CNAME", "TXT").
    #: Example: "TXT"
    record_type = models.CharField(max_length=255)

    #: The value of the DNS record (e.g., "abc123xyz").
    #: Example: "abc123xyz"
    record_value = models.CharField(max_length=255)

    #: The time-to-live (TTL) for the DNS record, in seconds.
    #: Example: 600
    record_ttl = models.IntegerField(default=600, blank=True, null=True)


__all__ = ["CustomDomainDNS"]
