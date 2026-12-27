"""
``manage.py verify_dns_configuration``: check the platform's DNS zones and records, and create those that are missing.

It works with the cloud provider's DNS service, e.g. AWS Route53, through the platform's infrastructure services, so it
changes real DNS records. It never overwrites an A record that exists.
"""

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
    Verify the DNS zones and records that the platform needs, in the cloud provider's DNS, e.g. AWS Route53.

    These are the domains of an installation whose root domain is ``example.com`` and whose subdomain is ``platform``.
    Each one has a zone of its own, which the zone immediately above it delegates to with NS records:

    - ``example.com`` is the root domain. Its zone is created by hand, before Smarter is installed. The command only
      verifies it, and fails if it is missing.
    - ``platform.example.com`` is the platform's domain, and ``api.platform.example.com`` is its api's. Terraform
      normally creates their zones.
    - ``local.example.com`` and ``api.local.example.com`` are the domains of local development environments.
    - ``alpha.platform.example.com`` and ``alpha.api.platform.example.com`` are the domains of an environment other than
      production, e.g. alpha.

    The command creates any zone but the root domain's, and any A or NS record, that is missing. A domain is delegated
    from the zone immediately above it, because resolvers ignore its NS records in a higher zone: records for
    ``api.platform.example.com`` in the ``example.com`` zone have no effect, since ``platform.example.com`` is itself
    delegated.

    An A record that exists is never overwritten. One that doesn't point at the platform's load balancer, e.g. because a
    CDN serves the domain, is reported rather than verified. The local domains are the exception: every platform under
    the root domain shares them, so their A record may point at another platform's load balancer, and is verified.

    The command runs on each deployment, and an administrator can run it to diagnose or repair the DNS of an
    installation. It fails, with a message, if the cloud provider is not configured, or its DNS service is not ready.
    See :class:`~smarter.apps.core.infrastructure.services.dns.DNSService`.
    """

    log_prefix = f"{logging.SmarterFormattedText.text(__name__)}.Command()"
    """The start of this command's error messages: the module's name, and the class's."""

    unchanged_a_record_domains: list[str]
    """The domains whose A record points somewhere other than the platform's load balancer, and was left unchanged."""

    def get_any_A_record(self) -> DNSRecord:
        """
        Return the first A record found in the zones of the platform's domains.

        :returns: The record.
        :raises SmarterConfigurationError: If the DNS service is not ready, or no domain has an A record.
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

        It is the A record of the platform's domain, e.g. ``platform.example.com``. If CloudFront serves the platform
        (issue #1301), it is the record that smarter-infrastructure keeps pointed at the load balancer behind it,
        ``origin.platform.example.com``: see
        :meth:`~smarter.apps.core.infrastructure.services.dns.DNSService.get_origin_a_record`.

        The root domain isn't necessarily served by the platform: it may be a marketing site behind a CDN. Its A record
        is used only if the platform's domain doesn't have one yet, e.g. in a new installation.

        :returns: The A record.
        :raises SmarterConfigurationError: If neither the platform's domain nor the root domain has an A record.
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
        Verify a domain's zone, its A record, and its delegation from the zone above it, creating what is missing.

        An A record that exists is left unchanged, wherever it points.

        :param child_domain: The domain to verify, e.g. ``api.platform.example.com``.
        :param parent_domain: The domain immediately above it, whose zone holds the NS records that delegate to it, e.g.
            ``platform.example.com``.
        :param a_record: The A record of the platform's load balancer, from :meth:`get_load_balancer_a_record`.
        :param shared: Whether every platform under the root domain shares the domain, as they do the local ones. Its A
            record belongs to the platform that created it, so one that points elsewhere counts as verified.
        :returns: True if the domain's A record points at the load balancer, or the domain is shared. False if the
            record points elsewhere, or the DNS service is not ready.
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
        Verify a domain, and record the result.

        A verified domain is added to ``verified_domains``. One whose A record points elsewhere is added to
        :attr:`unchanged_a_record_domains`.

        :param child_domain: The domain to verify.
        :param parent_domain: The domain immediately above it.
        :param a_record: The A record of the platform's load balancer.
        :param verified_domains: The domains verified so far, which the method adds to.
        :param shared: Whether every platform under the root domain shares the domain. See
            :meth:`verify_domain_delegated_from_parent`.
        """
        if self.verify_domain_delegated_from_parent(
            child_domain=child_domain, parent_domain=parent_domain, a_record=a_record, shared=shared
        ):
            verified_domains.append(child_domain)
        else:
            self.unchanged_a_record_domains.append(child_domain)

    def verify_root_domain_dns_config(self):
        """
        Verify the DNS zone of the root domain, e.g. ``example.com``, which this command never creates.

        The zone must exist, and hold an A record for the domain. The NS records that delegate its subdomains are
        listed, for information. If the DNS service is not ready, the check is skipped, with a warning.

        :raises SmarterConfigurationError: If the zone, or its A record, doesn't exist.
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
        Verify every domain that the platform uses in this environment, starting from the root domain.

        The local environment needs only the root domain and the local ones. Any other needs all of those that the
        class's docstring lists, and those named after the environment only if it isn't production.

        :returns: The domains that were verified. Those whose A record points elsewhere are in
            :attr:`unchanged_a_record_domains` instead.
        :raises SmarterConfigurationError: If the DNS service is not ready, or the root domain's zone or A record
            doesn't exist.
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
        """
        Verify the platform's domains, then list those that were verified and those whose A record points elsewhere.

        A cloud provider that is not configured, or a configuration error, fails the command with a message.

        :param args: Unused.
        :param options: Unused.
        """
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
