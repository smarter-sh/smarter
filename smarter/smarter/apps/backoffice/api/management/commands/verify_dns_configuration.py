"""This module verifies the DNS resources required by the Smarter platform, in the cloud provider's DNS."""

from smarter.apps.core.infrastructure.services import infrastructure
from smarter.apps.core.infrastructure.services.dns import DNSRecord
from smarter.common.conf import smarter_settings
from smarter.common.const import SmarterEnvironments
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib import logging
from smarter.lib.django.management.base import SmarterCommand

logger = logging.getSmarterLogger(__name__)


class Command(SmarterCommand):
    """
    Management command for verifying the DNS resources required by the.

    Smarter platform, in the cloud provider's DNS, e.g. AWS Route53. The general
    structure of DNS for a Smarter installation is as follows:

    - example.com
      The root domain with hosted zone in AWS Route53 in the AWS account. This
      should have been created independently of this code base. This command
      will only verify that the Hosted Zone for the root domain exists. If
      it is missing then the command will fail.
    - [platform].example.com
      The platform domain with hosted zone in AWS Route53 in the AWS account
      and NS records in the root domain hosted zone delegating to it.
      This should have been created as part of the Terraform infrastructure
      provisioning for the platform. But if not, this command will create it
      and add the necessary NS records to the root domain hosted zone.
    - api.[platform].example.com
      The API domain for the platform with hosted zone in AWS Route53 in the
      AWS account and NS records in the platform domain hosted zone delegating to it.
      This should have been created as part of the Terraform infrastructure
      provisioning for the platform. But if not, this command will create it and
      add the necessary NS records to the platform domain hosted zone.
    - local.example.com
      The local proxy domain with hosted zone in AWS Route53 in the AWS account
      and NS records in the root domain hosted zone delegating to it.
    - api.local.example.com
      The local API proxy domain with hosted zone in AWS Route53 in the AWS account
      and NS records in the local proxy domain hosted zone delegating to it.
    - [alpha].[platform].example.com
      A non-production platform domain with hosted zone in AWS Route53 in the AWS account
      and NS records in the platform domain hosted zone delegating to it.
    - [alpha].api.[platform].example.com
      A non-production API domain with hosted zone in AWS Route53 in the AWS
      account and NS records in the API domain hosted zone delegating to it.

    Each domain is delegated from the zone immediately above it. Resolvers ignore NS records for
    a domain in any zone higher than that, e.g. records for api.[platform].example.com in the
    example.com zone, because [platform].example.com is itself delegated.

    A child zone's existing A record is never overwritten. One that does not point at the
    platform's load balancer, e.g. one served by a CDN, is reported, rather than verified. The
    local proxy domains are the exception: every platform under the root domain shares them, so
    their A record may point at another platform's load balancer, and is verified.

    **Usage:**

    This command is intended to be run during deployment, or in running installations as part of DNS trouble shooting.
    It is useful for administrators and DevOps engineers as an automated tool to validate and/or
    repair DNS infrastructure in AWS Route53 for the Smarter platform.

    **Error Handling and Output:**

    - Raises clear exceptions and outputs descriptive error messages if any required DNS resource is missing or misconfigured.
    - Fails gracefully if the cloud provider is not configured, or its DNS service is not ready.
    - Reports the status of each verification and creation step, making it easy to identify and resolve issues.

    .. seealso::

        :py:class:`smarter.apps.core.infrastructure.services.dns.DNSService` - the DNS service used for DNS operations.
    """

    log_prefix = f"{logging.SmarterFormattedText.text(__name__)}.Command()"

    unchanged_a_record_domains: list[str]
    """Domains whose existing A record points somewhere other than the platform's load balancer, and was left unchanged."""

    def get_any_A_record(self) -> DNSRecord:
        """
        A records all resolve to the same AWS Classic Load Balancer.

        This is a simple traversal method to look for and retrieve an A record
        from the AWS Route53 hosted zone for any of the existing domains.
        """
        log_prefix = f"{self.log_prefix}.get_any_A_record()"
        if not infrastructure.dns.ready:
            raise SmarterConfigurationError(f"{log_prefix} the DNS service is not ready. Cannot proceed.")

        for some_domain in smarter_settings.all_domains:
            self.stdout.write(self.style.NOTICE(f"looking for an A record in {some_domain}..."))
            a_record = infrastructure.dns.get_environment_a_record(domain=some_domain)
            if a_record:
                self.stdout.write(self.style.SUCCESS(f"Found an A record in the zone for domain: {a_record.name}"))
                return a_record

        raise SmarterConfigurationError(
            f"{log_prefix} Checked the following domains: {smarter_settings.all_domains} but couldn't find an A record to propagate. Cannot proceed."
        )

    def get_load_balancer_a_record(self) -> DNSRecord:
        """
        Return the A record of the platform's load balancer, to copy to the platform's other domains.

        This is the A record of the platform domain, e.g. platform.example.com, or, when CloudFront
        fronts the platform (issue #1301), the record that smarter-infrastructure keeps pointed at
        the load balancer behind it, origin.platform.example.com
        (:meth:`~smarter.apps.core.infrastructure.services.dns.DNSService.get_origin_a_record`). The root
        domain, e.g. example.com, is not necessarily served by the platform: it may be a marketing
        site behind a CDN. Its A record is used only when the platform domain does not yet have one,
        e.g. in a new installation.

        :return: the A record of the platform's load balancer.
        :rtype: DNSRecord
        :raises SmarterConfigurationError: if neither the platform domain nor the root domain has an A record.
        """
        log_prefix = f"{self.log_prefix}.get_load_balancer_a_record()"
        dns = infrastructure.dns
        if dns.get_zone(smarter_settings.root_platform_domain) is not None:
            a_record = dns.get_origin_a_record(smarter_settings.root_platform_domain)
            if a_record:
                return a_record
        logger.warning(
            "%s has no A record. Falling back to the A record of the root domain %s, "
            "which must point at the platform's load balancer.",
            smarter_settings.root_platform_domain,
            smarter_settings.platform_root_domain,
        )
        a_record = dns.get_environment_a_record(domain=smarter_settings.platform_root_domain)
        if not a_record:
            raise SmarterConfigurationError(
                f"{log_prefix} Couldn't find an A record in the platform domain: "
                f"{smarter_settings.root_platform_domain}, or in the root domain: {smarter_settings.platform_root_domain}. "
                "Expected to find an 'A' record alias to the platform's load balancer. Cannot proceed."
            )
        return a_record

    def verify_domain_delegated_from_parent(
        self, child_domain: str, parent_domain: str, a_record: DNSRecord, shared: bool = False
    ) -> bool:
        """
        Verify the DNS zone for the child domain.

        example: api.platform.example.com

        - the zone for child_domain should exist.
        - the zone should contain an A record of the load balancer. An existing A record that points
          elsewhere, e.g. at a CDN, is left unchanged, and reported.
        - NS records for the child_domain zone should exist in the parent_domain zone. The parent is
          the zone immediately above the child: NS records in any zone above that one are ignored by
          resolvers, because the zone in between is itself delegated.

        :param child_domain: the child domain to verify. example: api.platform.example.com
        :type child_domain: str
        :param parent_domain: the parent domain that should have NS records delegating to the child domain. example: platform.example.com
        :type parent_domain: str
        :param a_record: an A record to use for verification and creation if needed. This should be an A record alias to the load balancer that serves the Smarter platform.
        :type a_record: DNSRecord
        :param shared: True for a domain that every platform under the root domain shares, such as
            the local proxy domains. Its existing A record belongs to whichever platform created
            it, so one that points elsewhere is expected, and counts as verified.
        :type shared: bool

        :return: True if the child domain's A record points at the load balancer, or the domain is shared,
            False if it points elsewhere and was left unchanged, or if the DNS service is not ready.
        :rtype: bool
        """

        self.stdout.write(f"{child_domain} is delegated from parent domain {parent_domain}.")
        dns = infrastructure.dns
        if not dns.ready:
            logger.warning(
                "the DNS service is not ready. Skipping DNS verification for %s.",
                child_domain,
            )
            return False

        parent_zone, _ = dns.get_or_create_zone(parent_domain)

        self.stdout.write(self.style.NOTICE("-" * 80))
        self.stdout.write(self.style.NOTICE(f"Verifying DNS configuration for {child_domain}"))
        self.stdout.write(self.style.NOTICE("-" * 80))

        child_zone, created = dns.get_or_create_zone(child_domain)
        if created:
            self.stdout.write(self.style.SUCCESS(f"Created DNS zone for child domain: {child_domain}"))
        else:
            self.stdout.write(self.style.SUCCESS(f"Verified DNS zone for child domain: {child_domain}"))

        self.stdout.write(self.style.NOTICE(f"Verify that an A record exists in child zone {child_domain}"))
        # Never overwrite an existing A record. The root domain's A record is not necessarily
        # the platform's load balancer, e.g. example.com may be served by a CDN. Overwriting
        # child records with it takes the whole platform offline.
        points_at_load_balancer = True
        existing_a_record = dns.get_record(child_zone.id, child_domain, "A")
        if existing_a_record is not None:
            if existing_a_record.same_target(a_record):
                self.stdout.write(self.style.SUCCESS(f"Verified A record for {child_domain}."))
            elif shared:
                self.stdout.write(
                    self.style.SUCCESS(
                        f"Verified A record for {child_domain}, which the platforms of {smarter_settings.platform_root_domain} share."
                    )
                )
            else:
                points_at_load_balancer = False
                # by design, e.g. a host that a CDN serves. The command's output says so once; the
                # targets, which are infrastructure host names, are only logged at DEBUG.
                logger.debug(
                    "A record for %s points at %s, not at the A record of %s (%s). Leaving it unchanged.",
                    child_domain,
                    existing_a_record.alias or existing_a_record.values,
                    a_record.name,
                    a_record.alias or a_record.values,
                )
                self.stdout.write(
                    self.style.NOTICE(
                        f"The A record for {child_domain} does not point at the platform's load balancer. Left it unchanged."
                    )
                )
        else:
            dns.get_or_create_record(
                zone_id=child_zone.id,
                name=child_domain,
                record_type="A",
                ttl=600,
                values=a_record.values,
                alias=a_record.alias,
            )
            self.stdout.write(self.style.SUCCESS(f"Created A record for {child_domain}."))

        self.stdout.write(
            self.style.NOTICE(f"Verify that NS records for {child_domain} exist in {parent_domain} zone.")
        )
        _, created = dns.get_or_create_record(
            zone_id=parent_zone.id,
            name=child_domain,
            record_type="NS",
            ttl=600,
            values=dns.get_name_servers(child_zone.id),
        )
        if created:
            self.stdout.write(self.style.SUCCESS(f"Created NS record for {child_domain} in {parent_domain}."))
        else:
            self.stdout.write(self.style.SUCCESS(f"Verified NS record for {child_domain} in {parent_domain}."))

        self.stdout.write(
            self.style.SUCCESS(
                f"Verified that {child_domain} is properly delegated from parent domain: {parent_domain}"
            )
        )
        return points_at_load_balancer

    def verify_child_domain(
        self,
        child_domain: str,
        parent_domain: str,
        a_record: DNSRecord,
        verified_domains: list[str],
        shared: bool = False,
    ) -> None:
        """
        Verify a child domain, and record the result.

        The child domain is appended to ``verified_domains`` if its A record points at the load
        balancer, and to :attr:`unchanged_a_record_domains` if it points elsewhere.

        :param child_domain: the child domain to verify.
        :type child_domain: str
        :param parent_domain: the zone immediately above the child domain.
        :type parent_domain: str
        :param a_record: the A record of the platform's load balancer.
        :type a_record: DNSRecord
        :param verified_domains: the domains verified so far.
        :type verified_domains: list[str]
        :param shared: True for a domain that every platform under the root domain shares. See
            :meth:`verify_domain_delegated_from_parent`.
        :type shared: bool
        :return: None
        """
        if self.verify_domain_delegated_from_parent(
            child_domain=child_domain, parent_domain=parent_domain, a_record=a_record, shared=shared
        ):
            verified_domains.append(child_domain)
        else:
            self.unchanged_a_record_domains.append(child_domain)

    def verify_root_domain_dns_config(self):
        """
        Verify the DNS zone for the root domain.

        ie example.com
        - the zone for the root domain should exist.
        - the zone should contain an A record of the load balancer.
        - the zone should contain NS records for the root domain (as is expected for any zone).

        :return: None
        """
        log_prefix = f"{self.log_prefix}.verify_root_domain_dns_config()"
        # Look for an A record in the root domain hosted zone
        self.stdout.write(self.style.NOTICE(f"Root domain DNS verification: {smarter_settings.platform_root_domain}"))
        self.stdout.write(
            self.style.NOTICE(f"Verify that a zone exists for the root domain: {smarter_settings.platform_root_domain}")
        )
        dns = infrastructure.dns
        if not dns.ready:
            logger.warning(
                "the DNS service is not ready. Skipping root domain DNS verification for %s.",
                smarter_settings.platform_root_domain,
            )
            return
        root_zone = dns.get_zone(smarter_settings.platform_root_domain)
        if root_zone is None:
            raise SmarterConfigurationError(
                f"{self.log_prefix} the DNS zone for root domain: {smarter_settings.platform_root_domain} does not exist. Cannot proceed."
            )
        self.stdout.write(
            self.style.SUCCESS(f"Verified the DNS zone for the root domain: {smarter_settings.platform_root_domain}.")
        )

        self.stdout.write(
            self.style.NOTICE(f"Verify that an A record exists in the zone for {smarter_settings.platform_root_domain}")
        )
        a_record = dns.get_environment_a_record(domain=smarter_settings.platform_root_domain)
        if not a_record:
            raise SmarterConfigurationError(
                f"{log_prefix} Couldn't find an A record in the root domain: "
                f"{smarter_settings.platform_root_domain}. Expected to find an 'A' record alias to an AWS Route53 "
                "classic balancer. Cannot proceed."
            )
        self.stdout.write(self.style.SUCCESS(f"Found a propagatable A record in the zone for domain: {a_record.name}"))

        # check NS records in the root domain hosted zone
        self.stdout.write(
            self.style.NOTICE(
                f"Verify that we can retrieve a list of NS records from the zone for {smarter_settings.platform_root_domain}"
            )
        )
        # we're expecting NS records that delegate platform.example.com and local.example.com.
        ns_records = [record for record in dns.list_records(root_zone.id) if record.type == "NS"]
        additional_ns_records = [record.name for record in ns_records if record.name != root_zone.name]
        self.stdout.write(
            self.style.SUCCESS(
                f"Found {len(additional_ns_records)} sets of delegated NS records in the zone for domain: {smarter_settings.platform_root_domain}: {additional_ns_records}"
            )
        )

        self.stdout.write(
            self.style.SUCCESS(f"Verified root domain {smarter_settings.platform_root_domain} DNS configuration.")
        )

    def verify_base_dns_config(self) -> list[str]:
        """
        Verify the DNS zones for domains associated with the.

        Smarter platform. This includes any of the following domains depending
        on the configuration and the environment in which this command is
        being run:

        - example.com (root domain)
        - platform.example.com (platform domain)
        - api.platform.example.com (api domain)
        - local.example.com (local proxy domain)
        - api.local.example.com (local api proxy domain)
        - alpha.platform.example.com (non-production platform domain)
        - alpha.api.platform.example.com (non-production api domain)

        Domains whose delegation was verified, but whose existing A record points somewhere other
        than the platform's load balancer, are not returned. They are listed in
        :attr:`unchanged_a_record_domains` instead.

        :return: list of verified domains
        :rtype: list[str]
        """
        if not infrastructure.dns.ready:
            raise SmarterConfigurationError(f"{self.log_prefix} the DNS service is not ready. Cannot proceed.")

        verified_domains = []
        self.unchanged_a_record_domains = []
        self.stdout.write(
            self.style.NOTICE(
                f"Verifying DNS configuration for {smarter_settings.platform_root_domain}, {smarter_settings.root_platform_domain} and {smarter_settings.root_api_domain}"
            )
        )

        # 1. Root domain zone verification, ie example.com. This needs to exist in the cloud's DNS
        #    independent of this code base.
        # ---------------------------------------------------------------------
        self.verify_root_domain_dns_config()
        verified_domains.append(smarter_settings.platform_root_domain)
        a_record = self.get_load_balancer_a_record()

        # ---------------------------------------------------------------------
        # 2. platform domain hosted zone verification. ie platform.example.com
        # ---------------------------------------------------------------------
        if smarter_settings.environment != SmarterEnvironments.LOCAL:
            self.verify_child_domain(
                child_domain=smarter_settings.root_platform_domain,
                parent_domain=smarter_settings.platform_root_domain,
                a_record=a_record,
                verified_domains=verified_domains,
            )
        else:
            self.stdout.write(
                self.style.NOTICE(
                    f"Skipping hosted zone verification for {smarter_settings.root_platform_domain} because environment is {SmarterEnvironments.LOCAL}."
                )
            )

        # ---------------------------------------------------------------------
        # 3. Local proxy domain hosted zone verification. ie local.example.com
        # ---------------------------------------------------------------------
        self.verify_child_domain(
            child_domain=smarter_settings.root_proxy_domain,
            parent_domain=smarter_settings.platform_root_domain,
            a_record=a_record,
            verified_domains=verified_domains,
            shared=True,
        )

        # ---------------------------------------------------------------------
        # 4. Local api proxy domain hosted zone verification. ie api.local.example.com
        # ---------------------------------------------------------------------
        self.verify_child_domain(
            child_domain=smarter_settings.proxy_api_domain,
            parent_domain=smarter_settings.root_proxy_domain,
            a_record=a_record,
            verified_domains=verified_domains,
            shared=True,
        )

        if smarter_settings.environment == SmarterEnvironments.LOCAL:
            return verified_domains

        # ---------------------------------------------------------------------
        # 5. Api domain hosted zone verification. ie api.platform.example.com
        #    It is delegated from the platform domain, not the root domain: the
        #    platform domain is itself delegated, so resolvers never read NS
        #    records for api.platform.example.com in the root domain's zone.
        # ---------------------------------------------------------------------
        if smarter_settings.environment != SmarterEnvironments.LOCAL:
            self.verify_child_domain(
                child_domain=smarter_settings.root_api_domain,
                parent_domain=smarter_settings.root_platform_domain,
                a_record=a_record,
                verified_domains=verified_domains,
            )
        else:
            self.stdout.write(
                self.style.NOTICE(
                    f"Skipping hosted zone verification for {smarter_settings.root_api_domain} because environment is {SmarterEnvironments.LOCAL}."
                )
            )

        # ---------------------------------------------------------------------
        # 6. non-production platform domain hosted zone verification.
        # ie alpha.platform.example.com
        # ---------------------------------------------------------------------
        if smarter_settings.environment_platform_domain != smarter_settings.root_platform_domain:
            self.verify_child_domain(
                child_domain=smarter_settings.environment_platform_domain,
                parent_domain=smarter_settings.root_platform_domain,
                a_record=a_record,
                verified_domains=verified_domains,
            )

        # ---------------------------------------------------------------------
        # 7. Environment specific domain hosted zone verification.
        # ie alpha.api.platform.example.com
        # ---------------------------------------------------------------------
        if smarter_settings.environment_api_domain != smarter_settings.root_api_domain:
            self.verify_child_domain(
                child_domain=smarter_settings.environment_api_domain,
                parent_domain=smarter_settings.root_api_domain,
                a_record=a_record,
                verified_domains=verified_domains,
            )

        return verified_domains

    def handle(self, *args, **options):
        """Verify DNS configuration."""
        self.handle_begin()

        if not infrastructure.ready:
            # fail gracefully if the cloud provider is not configured
            self.handle_completed_failure(
                msg=f"{self.log_prefix} the cloud provider is not configured. Cannot proceed."
            )
            return

        try:
            verified_domains = self.verify_base_dns_config()
        except SmarterConfigurationError as exc:
            self.handle_completed_failure(exc)
            return

        if len(verified_domains) > 0:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Verified platform level DNS infrastructure for the following domains: {', '.join(verified_domains)}"
                )
            )
        if self.unchanged_a_record_domains:
            self.stdout.write(
                self.style.NOTICE(
                    f"Delegated, but A record left unchanged because it does not point at the platform's load balancer: {', '.join(self.unchanged_a_record_domains)}"
                )
            )

        self.handle_completed_success()
