"""Signals for the customdomain app.

These signals are sent during a custom domain's lifecycle: its registration with the cloud provider's DNS,
the creation of its DNS records, and its verification. Any resource that serves on a custom domain, e.g. an
LLMClient, listens for :data:`custom_domain_verified` to deploy itself on the domain.
"""

from django.dispatch import Signal

pre_register_custom_domain = Signal()
"""
Signal triggered before registering a custom domain.

Arguments:
    account_id (int): The ID of the account.
    domain_name (str): The name of the domain to be registered.

Example::

    pre_register_custom_domain.send(sender=register_custom_domain, account_id=account_id, domain_name=domain_name)
"""

pre_create_custom_domain_dns_record = Signal()
"""
Signal triggered before creating a DNS record for a custom domain.

Arguments:
    custom_domain_id (int): The id of the CustomDomain.
    record_name (str): The name of the DNS record.
    record_type (str): The type of the DNS record (e.g., A, CNAME).
    record_value (str): The value of the DNS record.
    record_ttl (int): The TTL (time to live) for the DNS record.

Example::

        pre_create_custom_domain_dns_record.send(
            sender=create_custom_domain_dns_record,
            custom_domain_id=custom_domain_id,
            record_name=record_name,
            record_type=record_type,
            record_value=record_value,
            record_ttl=record_ttl,
        )
"""
pre_verify_custom_domain = Signal()
"""
Signal triggered before verifying a custom domain.

Arguments:
    hosted_zone_id (str): The ID of the hosted zone for the custom domain.

Example::

    pre_verify_custom_domain.send(sender=verify_custom_domain, hosted_zone_id=hosted_zone_id)
"""

post_register_custom_domain = Signal()
"""
Signal triggered after registering a custom domain.

Arguments:
    account_id (int): The ID of the account.
    domain_name (str): The name of the registered domain.

Example::

    post_register_custom_domain.send(sender=register_custom_domain, account_id=account_id, domain_name=domain_name)
"""
post_create_custom_domain_dns_record = Signal()
"""
Signal triggered after creating a DNS record for a custom domain.

Arguments:
    custom_domain_id (int): The id of the CustomDomain.
    record_name (str): The name of the DNS record.
    record_type (str): The type of the DNS record (e.g., A, CNAME).
    record_value (str): The value of the DNS record.
    record_ttl (int): The TTL (time to live) for the DNS record.

Example::

        post_create_custom_domain_dns_record.send(
            sender=create_custom_domain_dns_record,
            custom_domain_id=custom_domain_id,
            record_name=record_name,
            record_type=record_type,
            record_value=record_value,
            record_ttl=record_ttl,
        )
"""
post_verify_custom_domain = Signal()
"""
Signal triggered after verifying a custom domain.

Arguments:
    hosted_zone_id (str): The ID of the hosted zone for the custom domain.

Example::

    post_verify_custom_domain.send(sender=verify_custom_domain, hosted_zone_id=hosted_zone_id)
"""


custom_domain_verification_status_changed = Signal()
"""
Signal sent when a custom domain's verification status changes, by.

:meth:`~smarter.apps.core.customdomain.models.CustomDomain.set_verification_status`.

The lists that show the status, e.g. the Custom Domain and LLMClient lists, listen for it to invalidate their
cached pages: the status is saved with ``update()``, which sends no ``post_save``.

Arguments:
    custom_domain_id (int): The id of the CustomDomain.
    verification_status (str): Its new status, one of ``CustomDomain.VerificationStatusChoices``.

Example::

    custom_domain_verification_status_changed.send(
        sender=CustomDomain, custom_domain_id=self.pk, verification_status=self.verification_status
    )
"""

custom_domain_verified = Signal()
"""
Signal sent when a custom domain's verification succeeds: its NS records are delegated to its hosted zone, and its.

certificate issuer, a cert-manager ClusterIssuer, is Ready.

The resources that serve on the domain listen for it, to deploy themselves on it. The customdomain app knows
nothing about them.

Arguments:
    custom_domain_id (int): The id of the CustomDomain.

Example::

    custom_domain_verified.send(sender=verify_custom_domain, custom_domain_id=custom_domain.id)
"""

broker_ready = Signal()
"""
Signal sent when a broker achieves a ready state.

Arguments:
    broker: The broker instance that is ready.

Example::

    # a broker sends it once, from its ready property
    self.send_broker_ready(broker_ready)
"""
