"""
The helper for Route53, Amazon's DNS, which stores the records of the platform's domains.

:class:`AWSRoute53` lists, creates and deletes *hosted zones*, each of which contains the records of one domain, and
changes the *record sets* in them. :class:`~smarter.apps.core.infrastructure.providers.aws.dns.Route53DNSService` uses
it to implement the platform's DNS service.

The operations that combine these requests, such as pointing a new host at the platform's load balancer, are the same
for every cloud, and are in :class:`~smarter.apps.core.infrastructure.services.dns.DNSService`.

**Two forms of an id.** Route53 returns the id of a hosted zone as ``/hostedzone/Z148QEXAMPLE8V``, but other tools show
only the last part. The methods accept both forms (:func:`hosted_zone_id`).
"""

# python stuff
import time
from typing import Optional

from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

from .base import AWSBase
from .exceptions import AWSNotReadyError

logger = logging.getSmarterLogger(__name__)

HOSTED_ZONE_PREFIX = "/hostedzone/"


def hosted_zone_id(value: str) -> str:
    """
    Return the id of a hosted zone without the prefix ``/hostedzone/``.

    :param value: The id, with or without the prefix.
    :returns: The id, e.g. ``Z148QEXAMPLE8V``.
    """
    return str(value).split("/")[-1]


class AWSRoute53(AWSBase):
    """
    The hosted zones of the platform's AWS account, and the DNS records in them.

    A hosted zone corresponds to one domain, such as ``api.example.com``, and AWS charges for each monthly. Its record
    sets connect host names with addresses.

    :class:`~smarter.apps.core.infrastructure.providers.aws.dns.Route53DNSService` creates one instance when it is first
    used. The methods accept and return dicts in the format of the Route53 API, and let the exceptions of boto3 through,
    except for a zone that does not exist. Route53 ends every name with a dot, which is ignored when a domain is
    compared.
    """

    _client = None
    _client_type: str = "route53"

    @property
    def route53(self):
        """
        The boto3 client of Route53.

        :raises AWSNotReadyError: If AWS does not accept the credentials.
        """
        if not self.ready or not self.client:
            raise AWSNotReadyError(f"{self.formatted_class_name} is not ready to interact with AWS Route53.")
        return self.client

    def list_hosted_zones(self) -> list[SmarterDictType]:
        """
        Return every hosted zone of the account, public and private.

        :returns: The hosted zones, without their name servers, which this request does not return.
        """
        zones: list[SmarterDictType] = []
        for page in self.route53.get_paginator("list_hosted_zones").paginate():
            zones.extend(page["HostedZones"])
        return zones

    def get_hosted_zone(self, domain_name: str) -> Optional[SmarterDictType]:
        """
        Return the hosted zone of a domain.

        Route53 cannot be asked for a zone by its domain, so all the zones of the account are listed. If the domain has
        several zones, e.g. a public and a private one, the first is returned.

        :param domain_name: The domain, with or without a final dot.
        :returns: The hosted zone, without its name servers, or None if there is none.
        """
        domain_name = domain_name.rstrip(".")
        for zone in self.list_hosted_zones():
            if zone["Name"].rstrip(".") == domain_name:
                return zone
        return None

    def get_hosted_zone_by_id(self, zone_id: str) -> Optional[SmarterDictType]:
        """
        Return a hosted zone, together with its name servers.

        The result has this form:

        .. code-block:: json

            {
                "HostedZone": {"Id": "/hostedzone/Z148QEXAMPLE8V", "Name": "example.com."},
                "DelegationSet": {"NameServers": ["ns-2048.awsdns-64.com", "ns-2049.awsdns-65.net"]}
            }

        :param zone_id: The id of the hosted zone, with or without the prefix ``/hostedzone/``.
        :returns: The response of Route53, or None if the zone does not exist.
        """
        try:
            return self.route53.get_hosted_zone(Id=hosted_zone_id(zone_id))
        except self.route53.exceptions.NoSuchHostedZone:
            return None

    def create_hosted_zone(self, domain_name: str) -> SmarterDictType:
        """
        Create a public hosted zone, for which AWS charges monthly.

        Route53 permits several zones for one domain, so the method creates another even if the domain has one. The
        caller must check first.

        :param domain_name: The domain, e.g. ``example.com``.
        :returns: The response of Route53, with the ``HostedZone`` and its ``DelegationSet``, which contains the name
            servers.
        """
        return self.route53.create_hosted_zone(
            Name=domain_name,
            CallerReference=str(time.time()),  # Unique string used to identify the request
            HostedZoneConfig={"Comment": "Managed by Smarter", "PrivateZone": False},
        )

    def list_record_sets(self, zone_id: str) -> list[SmarterDictType]:
        """
        Return every record set of a hosted zone.

        :param zone_id: The id of the hosted zone.
        :returns: The record sets, in the format of the Route53 API.
        """
        record_sets: list[SmarterDictType] = []
        paginator = self.route53.get_paginator("list_resource_record_sets")
        for page in paginator.paginate(HostedZoneId=hosted_zone_id(zone_id)):
            record_sets.extend(page["ResourceRecordSets"])
        return record_sets

    def change_record_set(self, zone_id: str, action: str, record_set: SmarterDictType) -> None:
        """
        Create, replace or delete one record set.

        :param zone_id: The id of the hosted zone.
        :param action: ``CREATE``, which fails if the record set exists, ``UPSERT``, which replaces it, or ``DELETE``.
        :param record_set: The record set, in the format of the Route53 API. For ``DELETE``, it must be identical to the
            existing one.
        """
        logger.debug("%s %s %s", zone_id, action, record_set)
        self.route53.change_resource_record_sets(
            HostedZoneId=hosted_zone_id(zone_id),
            ChangeBatch={"Changes": [{"Action": action, "ResourceRecordSet": record_set}]},
        )

    def delete_hosted_zone(self, zone_id: str) -> None:
        """
        Delete a hosted zone, after deleting its record sets.

        Route53 refuses to delete a zone that still contains records, except for the NS and SOA records that it manages
        itself.

        :param zone_id: The id of the hosted zone.
        """
        for record_set in self.list_record_sets(zone_id):
            if record_set["Type"] not in ("NS", "SOA"):
                self.change_record_set(zone_id, "DELETE", record_set)
        self.route53.delete_hosted_zone(Id=hosted_zone_id(zone_id))


__all__ = ["AWSRoute53", "hosted_zone_id"]
