"""
The DNS service: the zones and records with which the hosts of the platform and of its customers are found.

Each deployed LLMClient has a host name, and a customer can use a domain of their own. Both require DNS records, in a
zone that a cloud provider manages. This module creates, finds and deletes the zones and records in the same way for
every cloud.

**What it provides**

- :class:`DNSService`: the operations, available as :data:`smarter.apps.core.infrastructure.services.infrastructure`
  ``.dns``. A provider implements only the primitives, the abstract methods whose names begin with an underscore, e.g.
  :class:`~smarter.apps.core.infrastructure.providers.aws.dns.Route53DNSService`. The operations are built on them here,
  once, together with their signals, so they behave the same in every cloud.
- :class:`DNSZone` and :class:`DNSRecord`: provider-independent descriptions. Their names are in lower case, and never
  have a trailing dot.

**How it works**

For example, an LLMClient is deployed at ``support.3141-5926-5359.api.example.com``:

1. The deployment task calls :meth:`DNSService.create_domain_a_record`, with the host and its parent domain,
   ``api.example.com``.
2. :meth:`DNSService.get_origin_a_record` finds the record that points at the platform's load balancer.
3. :meth:`DNSService.get_or_create_record` creates a record with the same target for the new host, and waits for it to
   appear in the zone.

**Rules**

- **Local hosts are refused.** ``localhost`` cannot exist in public DNS. In the local environment, the API domain is
  replaced by a proxy domain that can (:meth:`DNSService.resolve_domain`).
- **A Celery task must not sleep.** It passes ``max_attempts=1`` to :meth:`DNSService.get_or_create_record`, and
  schedules itself again if the record has not appeared (ADR-030, rule 2).
"""

import time
from abc import abstractmethod
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import urlparse

from smarter.common.conf import smarter_settings
from smarter.common.conf.const import LOCAL_HOSTS
from smarter.common.const import SmarterEnvironments
from smarter.lib import logging
from smarter.lib.django.validators import SmarterValidator, SmarterValueError
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from ..const import DEFAULT_DNS_RECORD_TTL, InfrastructureServiceNames
from ..exceptions import DNSRecordTimeoutError, DNSServiceError, DNSZoneNotFoundError
from .base import InfrastructureService

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.INFRASTRUCTURE_LOGGING])

ORIGIN_LABEL = "origin"
"""
The label of the record that points at the load balancer when a CDN fronts a domain, e.g. ``origin.api.example.com``.

smarter-infrastructure creates it, in the zone of each domain that CloudFront fronts (issue #1301).
"""

RESOURCE_TYPE_ZONE = "dns.zone"
RESOURCE_TYPE_RECORD = "dns.record"


def normalize_name(name: str) -> str:
    """
    Return a DNS name in lower case and without its trailing dot.

    :param name: The name, e.g. ``Example.com.``.
    :returns: The normalized name, e.g. ``example.com``.
    """
    return str(name).rstrip(".").lower()


@dataclass
class DNSZone:
    """
    The part of the internet's directory of names that belongs to one domain, e.g. ``example.com``.

    The Domain Name System (DNS) translates names into addresses. Whoever controls a domain keeps its entries, the DNS
    records, in a zone, and name servers answer the internet's questions from it. Smarter works with two kinds:

    - the zone of the platform's own API domain, e.g. ``api.example.com``, to which it adds a record for each chatbot
      that is deployed;
    - a zone for each domain that a customer registers, e.g. ``acme.example``, so that the customer's chatbots can use
      it.

    A zone has an effect only if its domain is *delegated* to it: the customer enters the zone's name servers at the
    company where the domain was bought. A provider's implementation creates an instance when it finds or creates a
    zone, e.g. an AWS Route53 hosted zone. The names are normalized when the instance is created
    (:func:`normalize_name`).

    **Fields**

    - ``id``: the provider's id of the zone, e.g. ``Z148QEXAMPLE8V``, which is required to read and change its records.
    - ``name``: the zone's domain, e.g. ``example.com``.
    - ``name_servers``: the servers that answer for the zone, to which the domain must be delegated. A provider may omit
      them when it finds a zone by its domain, as Route53 does. :meth:`DNSService.get_zone_by_id` always includes them.
    """

    id: str
    """The provider's id of the zone, e.g. ``Z148QEXAMPLE8V``."""

    name: str
    """The zone's domain, e.g. ``example.com``."""

    name_servers: list[str] = field(default_factory=list)
    """The zone's authoritative name servers, which a parent domain delegates the zone to."""

    def __post_init__(self):
        """Normalize the name of the zone and its name servers with :func:`normalize_name`."""
        self.name = normalize_name(self.name)
        self.name_servers = [normalize_name(ns) for ns in self.name_servers]


@dataclass
class DNSRecord:
    """
    One entry of a DNS zone, which says where a name leads or states a fact about it.

    For example:

    - an ``A`` record gives the IP addresses of the server that answers at ``api.example.com``;
    - a ``CNAME`` record says that a name is another name for a second one;
    - an ``NS`` record names the servers that are responsible for a domain;
    - a ``TXT`` record contains free text, often to prove to a third party that one controls the domain.

    The name and the type together identify a record within its :class:`DNSZone`, so a name with two IP addresses is one
    ``DNSRecord`` with two values. A provider's implementation creates an instance for each record that it reads, and
    :meth:`DNSService.get_or_create_record` creates one to describe the record that should exist. The name and the type
    are normalized when the instance is created.

    **Fields**

    - ``name`` and ``type``: e.g. ``api.example.com`` and ``A``.
    - ``ttl``: how long a resolver may cache the record, in seconds, or None for an alias record.
    - ``values``: the targets, e.g. IP addresses. The list is empty for an alias record.
    - ``alias``: a target that only the provider understands, such as an AWS load balancer, instead of values.
    """

    name: str
    """The record's name, e.g. ``api.example.com``."""

    type: str
    """The record's type, e.g. ``A``, ``CNAME``, ``NS`` or ``TXT``."""

    ttl: Optional[int] = None
    """How long a resolver may cache the record, in seconds, or None for an alias record."""

    values: list[str] = field(default_factory=list)
    """The record's values, e.g. IP addresses."""

    alias: Optional[SmarterDictType] = None
    """A provider-specific alias target, e.g. an AWS load balancer, in place of values."""

    def __post_init__(self):
        """Normalize the name of the record, convert its type to upper case, and its values to strings."""
        self.name = normalize_name(self.name)
        self.type = str(self.type).upper()
        self.values = [str(value) for value in self.values]

    @property
    def target(self) -> str:
        """
        The record's target as text: its values, joined with commas, or the host name of its alias.

        AWS, the only provider that has aliases, names the host of an alias ``DNSName``.
        """
        if self.alias:
            alias_host = self.alias.get("DNSName", "")
            return normalize_name(str(alias_host))
        return ",".join(self.values)

    def same_target(self, other: "DNSRecord") -> bool:
        """
        Return whether another record has the same values, or the same alias.

        The names, the types and the TTLs are not compared, nor is the order of the values.

        :param other: The record to compare with.
        :returns: True if the targets are the same.
        """
        if self.alias or other.alias:
            return self.alias == other.alias
        return {v.rstrip(".") for v in self.values} == {v.rstrip(".") for v in other.values}


class DNSService(InfrastructureService):
    """
    The means by which Smarter gives its chatbots and its customers' domains their addresses on the internet.

    A chatbot cannot be reached until a DNS record connects its host name with the platform's load balancer. This
    service finds, creates and deletes such records, and the zones that contain them, in the DNS of the platform's
    cloud. The cloud provider creates the service, and :data:`smarter.apps.core.infrastructure.services.infrastructure`
    ``.dns`` returns it. The most used methods are:

    - :meth:`create_domain_a_record`: point a new host at the platform's load balancer;
    - :meth:`get_or_create_zone` and :meth:`get_name_servers`: register a customer's domain, and obtain the name servers
      to which the customer must delegate it;
    - :meth:`get_or_create_record` and :meth:`delete_record`: manage any other record.

    A subclass implements the primitives, the abstract methods whose names begin with an underscore. The operations
    validate the domain, call the primitives, send the resource signals and translate the errors, so a primitive does
    none of these.

    :param provider_name: The name of the provider, e.g. ``aws``.
    """

    service_name = InfrastructureServiceNames.DNS
    error_class = DNSServiceError

    billable_zones: bool = True
    """Whether the provider bills for zones, e.g. AWS Route53 bills each hosted zone monthly."""

    record_wait_attempts: int = 10
    """
    The maximum number of times to look for a new record.

    After the last one, :class:`DNSRecordTimeoutError` is raised.
    """

    record_wait_seconds: float = 15
    """The time between two attempts to find a new record, in seconds."""

    # --------------------------------------------------------------------------
    # primitives, which a provider implements
    # --------------------------------------------------------------------------
    @abstractmethod
    def _find_zone(self, domain: str) -> Optional[DNSZone]:
        """
        Return the zone of a domain.

        :param domain: The domain, normalized.
        :returns: The zone, or None if it does not exist.
        """

    @abstractmethod
    def _find_zone_by_id(self, zone_id: str) -> Optional[DNSZone]:
        """
        Return a zone, including its name servers.

        :param zone_id: The provider's id of the zone.
        :returns: The zone, or None if it does not exist.
        """

    @abstractmethod
    def _create_zone(self, domain: str) -> DNSZone:
        """
        Create a public zone.

        :param domain: The domain, normalized.
        :returns: The new zone, including its name servers.
        """

    @abstractmethod
    def _delete_zone(self, zone: DNSZone) -> None:
        """
        Delete a zone, together with its records.

        :param zone: The zone.
        """

    @abstractmethod
    def _list_records(self, zone_id: str) -> list[DNSRecord]:
        """
        Return all the records of a zone.

        :param zone_id: The provider's id of the zone.
        :returns: The records.
        """

    @abstractmethod
    def _upsert_record(self, zone_id: str, record: DNSRecord, create: bool) -> None:
        """
        Create a record, or replace the record that has the same name and type.

        :param zone_id: The provider's id of the zone.
        :param record: The record.
        :param create: True if the zone has no such record. A provider can then fail instead of overwriting a record
            that was created in the meantime.
        """

    @abstractmethod
    def _delete_record(self, zone_id: str, record: DNSRecord) -> None:
        """
        Delete a record.

        :param zone_id: The provider's id of the zone.
        :param record: The record, exactly as :meth:`_list_records` returned it.
        """

    def _sleep(self, seconds: float) -> None:
        """
        Wait between two attempts.

        Tests override the method, so that they do not wait.

        :param seconds: The duration, in seconds.
        """
        time.sleep(seconds)

    # --------------------------------------------------------------------------
    # domains
    # --------------------------------------------------------------------------
    @property
    def environment_api_domain(self) -> str:
        """
        The environment's API domain, as it exists in DNS, e.g. ``api.local.example.com``.

        In the local environment, ``smarter_settings.environment_api_domain`` is a localhost
        domain, which DNS cannot serve, so this is its proxy domain. It is
        ``smarter_settings.environment_api_dns_domain``, the zone in which LLMClients' default
        hosts are created, so that a record is deleted from the zone that it was created in.
        """
        return smarter_settings.environment_api_dns_domain

    def _proxy_domain(self, domain: str) -> str:
        """
        Replace the environment's API domain with its proxy domain, in the local environment only.

        :param domain: The domain, which may contain the environment's API domain.
        :returns: The domain as it exists in DNS, or ``domain`` unchanged in every other environment.
        """
        if (
            smarter_settings.environment == SmarterEnvironments.LOCAL
            and smarter_settings.environment_api_domain in domain
        ):
            proxy_domain = domain.replace(smarter_settings.environment_api_domain, self.environment_api_domain)
            logger.debug(
                "replacing %s with proxy domain %s",
                domain,
                proxy_domain,
            )
            return proxy_domain
        return domain

    def _refuse_local_host(self, domain: str) -> None:
        """
        Raise an exception if a domain is a local host, such as ``localhost``.

        :param domain: The domain.
        :raises SmarterValueError: If the domain is in ``LOCAL_HOSTS``.
        """
        host = urlparse(f"http://{domain}").netloc
        if host in LOCAL_HOSTS:
            raise SmarterValueError(f"Domain {host} is prohibited.")

    def resolve_domain(self, domain: str) -> str:
        """
        Validate a domain, and replace a local environment's API domain with its proxy domain.

        :param domain: A domain, e.g. ``example.api.localhost:9357``.
        :returns: The domain as it exists in DNS.
        :raises SmarterValueError: If the domain is invalid, or is a local host.
        """
        resolved = self._proxy_domain(domain)
        if resolved == domain:
            # catch-all to ensure that we never work with a local host.
            self._refuse_local_host(domain)
        SmarterValidator.validate_domain(domain)
        return resolved

    def resolve_record_name(self, name: str) -> str:
        """
        Convert the name of a record to the name that exists in DNS.

        It does the same as :meth:`resolve_domain`, but does not validate the name as a host name, because a record can
        have labels that a host name cannot, e.g. ``_acme-challenge.example.com``.

        :param name: The record's name.
        :returns: The name as it exists in DNS, normalized.
        :raises SmarterValueError: If the name is a local host.
        """
        name = normalize_name(name)
        resolved = self._proxy_domain(name)
        if resolved == name:
            self._refuse_local_host(name)
        return normalize_name(resolved)

    # --------------------------------------------------------------------------
    # zones
    # --------------------------------------------------------------------------
    def get_zone(self, domain: str) -> Optional[DNSZone]:
        """
        Return the zone of a domain.

        :param domain: The zone's domain, e.g. ``example.com``. A subdomain is not resolved to the zone of its parent.
        :returns: The zone, or None if it does not exist. Its name servers may be empty (:class:`DNSZone`).
        :raises InfrastructureNotReadyError: If the service is not ready.
        :raises SmarterValueError: If the domain is invalid, or is a local host.
        """
        self.require_ready()
        domain = self.resolve_domain(domain)
        with self.operation("get_zone"):
            return self._find_zone(normalize_name(domain))

    def get_zone_by_id(self, zone_id: str) -> Optional[DNSZone]:
        """
        Return a zone by its id.

        :param zone_id: The provider's id of the zone.
        :returns: The zone, with its name servers, or None if it does not exist.
        """
        self.require_ready()
        with self.operation("get_zone_by_id"):
            return self._find_zone_by_id(zone_id)

    def get_or_create_zone(self, domain: str) -> tuple[DNSZone, bool]:
        """
        Return the zone of a domain, and create it if it does not exist.

        A new zone is billable in most clouds, so it is announced with
        :data:`~smarter.apps.core.infrastructure.signals.billable_resource_creating` and
        :data:`~smarter.apps.core.infrastructure.signals.billable_resource_created`.

        :param domain: The zone's domain, e.g. ``example.com``.
        :returns: The zone, and whether it was created.
        """
        zone = self.get_zone(domain)
        if zone is not None:
            return zone, False
        domain = normalize_name(self.resolve_domain(domain))
        resource = self.creating_resource(RESOURCE_TYPE_ZONE, domain, billable=self.billable_zones)
        with self.operation("create_zone"):
            zone = self._create_zone(domain)
        self.created_resource(resource, resource_id=zone.id)
        logger.info("created DNS zone %s %s", zone.name, zone.id)
        return zone, True

    def delete_zone(self, domain: str) -> bool:
        """
        Delete the zone of a domain, and all of its records.

        This cannot be undone.

        :param domain: The zone's domain.
        :returns: True if the zone was deleted, False if it did not exist.
        """
        zone = self.get_zone(domain)
        if zone is None:
            return False
        resource = self.destroying_resource(RESOURCE_TYPE_ZONE, zone.name, zone.id, billable=self.billable_zones)
        with self.operation("delete_zone"):
            self._delete_zone(zone)
        self.destroyed_resource(resource)
        return True

    def get_name_servers(self, zone_id: str) -> list[str]:
        """
        Return the name servers of a zone, e.g. for a customer to delegate their domain to.

        :param zone_id: The provider's id of the zone.
        :returns: The name servers, without trailing dots.
        :raises DNSZoneNotFoundError: If the zone does not exist.
        """
        zone = self.get_zone_by_id(zone_id)
        if zone is None:
            raise DNSZoneNotFoundError(f"DNS zone {zone_id} does not exist.")
        return list(zone.name_servers)

    # --------------------------------------------------------------------------
    # records
    # --------------------------------------------------------------------------
    def list_records(self, zone_id: str) -> list[DNSRecord]:
        """
        Return all the records of a zone.

        :param zone_id: The provider's id of the zone.
        :returns: The records.
        :raises InfrastructureNotReadyError: If the service is not ready.
        """
        self.require_ready()
        with self.operation("list_records"):
            return self._list_records(zone_id)

    def get_record(self, zone_id: str, name: str, record_type: str) -> Optional[DNSRecord]:
        """
        Return a record of a zone.

        :param zone_id: The provider's id of the zone.
        :param name: The record's name, e.g. ``api.example.com``.
        :param record_type: The record's type, e.g. ``A``.
        :returns: The record, or None if it does not exist.
        """
        name = self.resolve_record_name(name)
        record_type = record_type.upper()
        for record in self.list_records(zone_id):
            if record.name == name and record.type == record_type:
                return record
        return None

    # pylint: disable=too-many-arguments
    def get_or_create_record(
        self,
        zone_id: str,
        name: str,
        record_type: str,
        ttl: Optional[int] = DEFAULT_DNS_RECORD_TTL,
        values: Optional[list[str]] = None,
        alias: Optional[SmarterDictType] = None,
        max_attempts: Optional[int] = None,
    ) -> tuple[DNSRecord, bool]:
        """
        Return a record that has the given target, and create or update the record if necessary.

        After a change, the method reads the zone until the record appears in it.

        :param zone_id: The provider's id of the zone.
        :param name: The record's name.
        :param record_type: The record's type.
        :param ttl: The time to live, in seconds. It is ignored for an alias record, and a record whose TTL alone
            differs is not updated.
        :param values: The record's values, e.g. IP addresses.
        :param alias: A target that only the provider understands, instead of values.
        :param max_attempts: The number of times to look for the record after it is written, :attr:`record_wait_seconds`
            apart. The default is :attr:`record_wait_attempts`, which suits a management command. A Celery task passes
            1, so that it never sleeps, and schedules itself to check again (ADR-030, rule 2). The next call finds the
            record that the first one wrote.
        :returns: The record, and True if it was created, or False if it was found or updated.
        :raises DNSRecordTimeoutError: If the record does not appear in the zone in time.
        """
        attempts = max_attempts or self.record_wait_attempts
        wanted = DNSRecord(
            name=self.resolve_record_name(name),
            type=record_type,
            ttl=None if alias else ttl,
            values=list(values or []),
            alias=alias,
        )
        existing = self.get_record(zone_id, wanted.name, wanted.type)
        if existing is not None and existing.same_target(wanted):
            return existing, False

        create = existing is None
        resource = self.creating_resource(RESOURCE_TYPE_RECORD, f"{wanted.name} {wanted.type}")
        with self.operation("upsert_record"):
            self._upsert_record(zone_id, wanted, create=create)

        for attempt in range(1, attempts + 1):
            record = self.get_record(zone_id, wanted.name, wanted.type)
            if record is not None:
                self.created_resource(resource, resource_id=zone_id)
                return record, create
            if attempt < attempts:
                logger.debug(
                    "waiting %s seconds for %s %s, attempt %s of %s",
                    self.record_wait_seconds,
                    wanted.name,
                    wanted.type,
                    attempt,
                    attempts,
                )
                self._sleep(self.record_wait_seconds)
        raise DNSRecordTimeoutError(
            f"DNS record {wanted.name} {wanted.type} did not appear in zone {zone_id} after {attempts} attempts."
        )

    def delete_record(self, zone_id: str, name: str, record_type: str) -> bool:
        """
        Delete a record.

        :param zone_id: The provider's id of the zone.
        :param name: The record's name.
        :param record_type: The record's type.
        :returns: True if the record was deleted, False if it did not exist.
        """
        record = self.get_record(zone_id, name, record_type)
        if record is None:
            return False
        resource = self.destroying_resource(RESOURCE_TYPE_RECORD, f"{record.name} {record.type}", zone_id)
        with self.operation("delete_record"):
            self._delete_record(zone_id, record)
        self.destroyed_resource(resource)
        return True

    # --------------------------------------------------------------------------
    # the platform's records
    # --------------------------------------------------------------------------
    def get_environment_a_record(self, domain: Optional[str] = None) -> Optional[DNSRecord]:
        """
        Return the A record of a domain, from the zone of the same name.

        :param domain: The domain. The default is the environment's, ``smarter_settings.environment_platform_domain``.
        :returns: The A record, or None if the domain has no zone or no A record.
        """
        domain = normalize_name(self.resolve_domain(domain or smarter_settings.environment_platform_domain))
        zone = self.get_zone(domain)
        if zone is None:
            return None
        return self.get_record(zone.id, domain, "A")

    def get_origin_a_record(self, domain: str) -> Optional[DNSRecord]:
        """
        Return the A record that points at the load balancer of a domain, so that it can be copied to another host.

        A content delivery network (CDN) may serve the domain itself. If smarter-infrastructure places CloudFront in
        front of the platform and API hosts (``edge_waf_enabled``, issue #1301), their A records point at CloudFront,
        and it creates ``origin.<domain>`` in the zone of each, which points at the load balancer. A host that
        CloudFront does not serve, such as that of a deployed LLMClient, must copy the latter. Without a CDN there is no
        such record, and the domain's own A record points at the load balancer.

        :param domain: The domain, e.g. ``api.example.com``.
        :returns: The A record of ``origin.<domain>`` if it exists, otherwise that of the domain, or None if there is
            neither.
        """
        domain = normalize_name(self.resolve_domain(domain))
        zone = self.get_zone(domain)
        if zone is None:
            return None
        origin_name = f"{ORIGIN_LABEL}.{domain}"
        origin_record = self.get_record(zone.id, origin_name, "A")
        if origin_record is not None:
            return origin_record
        domain_record = self.get_record(zone.id, domain, "A")
        return domain_record

    def create_domain_a_record(
        self, hostname: str, api_host_domain: str, zone_id: Optional[str] = None
    ) -> tuple[DNSRecord, bool]:
        """
        Point a host at the load balancer of its parent domain, by copying the parent's origin A record.

        For example, the host of an LLMClient, ``example.3141-5926-5359.api.example.com``, points at the load balancer
        of ``api.example.com``. See :meth:`get_origin_a_record`.

        :param hostname: The host.
        :param api_host_domain: The parent domain whose A record is copied.
        :param zone_id: The zone in which to create the record, e.g. that of a custom domain. The default is the zone of
            the parent domain, which is created if it does not exist.
        :returns: The record, and whether it was created.
        :raises DNSZoneNotFoundError: If the parent domain has no A record.
        :raises DNSRecordTimeoutError: If the new record does not appear in the zone in time.
        """
        hostname = normalize_name(self.resolve_domain(hostname))
        api_host_domain = normalize_name(self.resolve_domain(api_host_domain))
        if not zone_id:
            zone, _ = self.get_or_create_zone(api_host_domain)
            zone_id = zone.id
        a_record = self.get_origin_a_record(api_host_domain)
        if a_record is None:
            raise DNSZoneNotFoundError(f"{api_host_domain} has no A record to copy to {hostname}.")
        logger.debug(
            "copying the A record of %s to %s in zone %s",
            api_host_domain,
            hostname,
            zone_id,
        )
        return self.get_or_create_record(
            zone_id=zone_id,
            name=hostname,
            record_type="A",
            ttl=smarter_settings.app_llmclient_tasks_default_ttl,
            values=a_record.values,
            alias=a_record.alias,
        )


__all__ = ["ORIGIN_LABEL", "DNSRecord", "DNSService", "DNSZone", "normalize_name"]
