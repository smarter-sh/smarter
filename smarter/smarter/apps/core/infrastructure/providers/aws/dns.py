"""
DNS on AWS, with Route53: where the host names of the platform and of its customers are published.

Route53 is Amazon's DNS. A *hosted zone* contains the records of one domain, and its name servers answer the queries for
that domain from the entire internet. When Smarter deploys a chatbot at ``support.3141-5926-5359.api.example.com``, a
record in the hosted zone of ``api.example.com`` makes the name work.

:class:`Route53DNSService` implements the primitives of
:class:`~smarter.apps.core.infrastructure.services.dns.DNSService`, which contains the operations themselves. The
primitives call :class:`~smarter.apps.core.infrastructure.providers.aws.helpers.route53.AWSRoute53`, and translate
between AWS's descriptions and those of the platform:

- :func:`to_zone`: a hosted zone becomes a :class:`~smarter.apps.core.infrastructure.services.dns.DNSZone`;
- :func:`to_record`: a record set becomes a :class:`~smarter.apps.core.infrastructure.services.dns.DNSRecord`;
- :func:`to_record_set`: the reverse of the previous one.

**Differences from the general model**

- Route53 requires the value of a TXT record to be in double quotes. The quotes are added and removed here, and the
  platform never sees them.
- An *alias* record points at another AWS resource, such as a load balancer, and has no values and no TTL. Its target is
  copied without being interpreted.
- Route53 cannot look up a hosted zone by its domain, so the zones of the account are listed. The listing has no name
  servers.
"""

from typing import TYPE_CHECKING, Optional

from smarter.lib.typing import SmarterDictType

from ...services.dns import DNSRecord, DNSService, DNSZone
from .helpers.route53 import AWSRoute53, hosted_zone_id

if TYPE_CHECKING:
    from .provider import AWSProvider


def _unquote(value: str) -> str:
    """
    Remove the double quotes around the value of a TXT record, if it has them.

    :param value: The value, as Route53 returns it.
    :returns: The value without the quotes.
    """
    return value[1:-1] if len(value) >= 2 and value.startswith('"') and value.endswith('"') else value


def to_record(record_set: SmarterDictType) -> DNSRecord:
    """
    Convert a record set of Route53 to a :class:`DNSRecord`.

    :param record_set: The record set, as Route53 returns it, with its ``Name`` and ``Type``.
    :returns: The record. The values of a TXT record have no quotes.
    """
    record_type = str(record_set["Type"]).upper()
    values = [str(item["Value"]) for item in record_set.get("ResourceRecords", []) if "Value" in item]
    if record_type == "TXT":
        values = [_unquote(value) for value in values]
    return DNSRecord(
        name=record_set["Name"],
        type=record_type,
        ttl=record_set.get("TTL"),
        values=values,
        alias=record_set.get("AliasTarget"),
    )


def to_record_set(record: DNSRecord) -> SmarterDictType:
    """
    Convert a :class:`DNSRecord` to a record set of Route53.

    :param record: The record.
    :returns: The record set, as Route53 expects it. An alias record has an ``AliasTarget``, and any other a ``TTL`` and
        ``ResourceRecords``. The values of a TXT record are in quotes.
    """
    record_set: SmarterDictType = {"Name": record.name, "Type": record.type}
    if record.alias:
        record_set["AliasTarget"] = record.alias
        return record_set
    values = record.values
    if record.type == "TXT":
        values = [value if value.startswith('"') else f'"{value}"' for value in values]
    record_set["TTL"] = record.ttl
    record_set["ResourceRecords"] = [{"Value": value} for value in values]
    return record_set


def to_zone(hosted_zone: SmarterDictType, delegation_set: Optional[SmarterDictType] = None) -> DNSZone:
    """
    Convert a hosted zone of Route53 to a :class:`DNSZone`.

    :param hosted_zone: The hosted zone, as Route53 returns it, with its ``Id`` and ``Name``.
    :param delegation_set: The delegation set that Route53 returns with the zone, which contains the ``NameServers``, or
        None if it is not known.
    :returns: The zone. Its ``name_servers`` are empty without a delegation set.
    """
    return DNSZone(
        id=hosted_zone_id(hosted_zone["Id"]),
        name=hosted_zone["Name"],
        name_servers=list((delegation_set or {}).get("NameServers", [])),
    )


class Route53DNSService(DNSService):
    """
    The DNS of the platform's AWS account, in which Smarter publishes the host names of chatbots and custom domains.

    Route53 stores the zones and answers the DNS queries. The operator creates the zone of the platform's own domain
    with Terraform, and Smarter adds records to it. When a customer registers a domain of their own, Smarter creates a
    zone for it, for which AWS charges monthly.

    :class:`~smarter.apps.core.infrastructure.providers.aws.provider.AWSProvider` creates the service. The operations,
    such as :meth:`get_or_create_zone`, are inherited, and send the signals that record each change in the ledger. This
    class implements only the primitives that they call.

    :param provider: The AWS provider, whose credentials are used.
    """

    def __init__(self, provider: "AWSProvider", **kwargs):
        super().__init__(provider_name=provider.provider_name, **kwargs)
        self.provider = provider
        self._route53: Optional[AWSRoute53] = None

    @property
    def ready(self) -> bool:
        """Whether AWS accepts the platform's credentials.

        Their permissions for Route53 are not verified.
        """
        return self.provider.ready

    @property
    def route53(self) -> AWSRoute53:
        """
        The helper that calls the Route53 API, created when it is first used.

        :raises InfrastructureConfigurationError: In the unit tests, unless the provider permits it.
        """
        if self._route53 is None:
            self.provider.require_live()
            self._route53 = AWSRoute53()
            self.connection_state(True)
        return self._route53

    def _find_zone(self, domain: str) -> Optional[DNSZone]:
        """
        Return the hosted zone of a domain, by listing those of the account.

        :param domain: The domain, normalized.
        :returns: The zone, without its name servers, or None if there is none.
        """
        hosted_zone = self.route53.get_hosted_zone(domain)
        return to_zone(hosted_zone) if hosted_zone else None

    def _find_zone_by_id(self, zone_id: str) -> Optional[DNSZone]:
        """
        Return the hosted zone that has an id.

        :param zone_id: The id of the zone.
        :returns: The zone, with its name servers, or None if there is none.
        """
        response = self.route53.get_hosted_zone_by_id(zone_id)
        if not response:
            return None
        return to_zone(response["HostedZone"], response.get("DelegationSet"))

    def _create_zone(self, domain: str) -> DNSZone:
        """
        Create a public hosted zone.

        :param domain: The domain, normalized.
        :returns: The zone, with its name servers.
        """
        response = self.route53.create_hosted_zone(domain)
        return to_zone(response["HostedZone"], response.get("DelegationSet"))

    def _delete_zone(self, zone: DNSZone) -> None:
        """
        Delete a hosted zone and all its records.

        :param zone: The zone.
        """
        self.route53.delete_hosted_zone(zone.id)

    def _list_records(self, zone_id: str) -> list[DNSRecord]:
        """
        Return the records of a hosted zone.

        :param zone_id: The id of the zone.
        :returns: The records, including the NS and SOA records that Route53 creates.
        """
        return [to_record(record_set) for record_set in self.route53.list_record_sets(zone_id)]

    def _upsert_record(self, zone_id: str, record: DNSRecord, create: bool) -> None:
        """
        Write a record to a hosted zone.

        :param zone_id: The id of the zone.
        :param record: The record.
        :param create: True to send the action ``CREATE``, which fails if the record exists. False to send ``UPSERT``,
            which replaces it.
        """
        self.route53.change_record_set(zone_id, "CREATE" if create else "UPSERT", to_record_set(record))

    def _delete_record(self, zone_id: str, record: DNSRecord) -> None:
        """
        Delete a record of a hosted zone.

        :param zone_id: The id of the zone.
        :param record: The record. Route53 requires its values and TTL to be the same as those of the existing record.
        """
        self.route53.change_record_set(zone_id, "DELETE", to_record_set(record))


__all__ = ["Route53DNSService", "to_record", "to_record_set", "to_zone"]
