"""
Signal receivers: the log of each custom domain's lifecycle, and the cleanup that follows a change to one.

A custom domain changes in the database, in the cloud provider's DNS and in the Kubernetes cluster. The receivers in
this module keep the caches and the cluster consistent with the database, and log each step, so that an operator can
trace how a domain was registered and why it is not verified.

**What the receivers do besides logging**

- :func:`custom_domain_saved` and :func:`custom_domain_deleted` invalidate the cached list of verified domains, which
  Django's ``ALLOWED_HOSTS`` reads (:mod:`smarter.apps.core.customdomain.allowed_hosts`).
- :func:`custom_domain_deleted` also queues the deletion of the domain's ClusterIssuer.
- :func:`handle_custom_domain_verification_status_changed` invalidates the cached pages of the Custom Domain list.
- ``connect_listview_cache()``, which the module calls when Django imports it, invalidates the same pages whenever one
  of the models that the list shows is saved or deleted.

The other receivers only log the signals of :mod:`smarter.apps.core.customdomain.signals`.
"""

# pylint: disable=W0613,C0115
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from smarter.apps.core.manifest.broker import AbstractBroker
from smarter.lib import logging
from smarter.lib.django.listview_cache import (
    connect_listview_cache,
    invalidate_listview_cache,
)
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .const import (
    CUSTOM_DOMAIN_LISTVIEW_CACHE_KIND,
    CUSTOM_DOMAIN_LISTVIEW_CACHE_MODELS,
)
from .models import CustomDomain, CustomDomainDNS, get_cached_verified_domains
from .signals import (
    broker_ready,
    custom_domain_verification_status_changed,
    post_create_custom_domain_dns_record,
    post_register_custom_domain,
    post_verify_custom_domain,
    pre_create_custom_domain_dns_record,
    pre_register_custom_domain,
    pre_verify_custom_domain,
)
from .tasks.queue import queue_delete_cluster_issuer

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.RECEIVER_LOGGING, SmarterWaffleSwitches.CUSTOM_DOMAIN_LOGGING]
)

module_prefix = __name__


@receiver(post_save, sender=CustomDomain)
def custom_domain_saved(sender, instance: CustomDomain, created: bool, **kwargs):
    """
    Log the creation or update of a CustomDomain, and invalidate the cached list of verified domains.

    A verified domain's name may have changed, and Django's ``ALLOWED_HOSTS`` reads the cached list.

    :param sender: The model class, ``CustomDomain``.
    :param instance: The saved CustomDomain.
    :param created: True if the row was created, False if it was updated.
    :param kwargs: Other signal arguments (unused).
    """
    if created:
        logger.info("created %s", instance.domain_name)
    else:
        logger.info("updated %s", instance.domain_name)
    # a verified domain's name may have changed, and Django's ALLOWED_HOSTS reads the list.
    get_cached_verified_domains.invalidate()  # type: ignore[attr-defined]


@receiver(post_delete, sender=CustomDomain)
def custom_domain_deleted(sender, instance: CustomDomain, **kwargs):
    """
    Queue the deletion of a deleted CustomDomain's ClusterIssuer, and invalidate the cached list of verified domains.

    The ClusterIssuer is cluster-scoped, so nothing else deletes it. Only a domain with a DNS zone can have an issuer,
    because verification creates the issuer after the domain is delegated to the zone. The task is queued when the
    transaction commits, so a deletion that is rolled back leaves the issuer in place. The task keeps an issuer that
    another CustomDomain of the same domain needs.

    :param sender: The model class, ``CustomDomain``.
    :param instance: The deleted CustomDomain.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info("deleted %s", instance.domain_name)
    # Django's ALLOWED_HOSTS reads the verified domains: a deleted one no longer serves anything.
    get_cached_verified_domains.invalidate()  # type: ignore[attr-defined]
    if not instance.aws_hosted_zone_id:
        return
    queue_delete_cluster_issuer(instance.domain_name)


@receiver(post_save, sender=CustomDomainDNS)
def custom_domain_dns_saved(sender, instance: CustomDomainDNS, created: bool, **kwargs):
    """
    Log the creation or update of a CustomDomainDNS, with its custom domain's name.

    :param sender: The model class, ``CustomDomainDNS``.
    :param instance: The saved CustomDomainDNS.
    :param created: True if the row was created, False if it was updated.
    :param kwargs: Other signal arguments (unused).
    """
    if created:
        logger.info("created %s", instance.custom_domain.domain_name)
    else:
        logger.info("updated %s", instance.custom_domain.domain_name)


@receiver(pre_register_custom_domain, dispatch_uid=module_prefix + ".pre_register_custom_domain")
def handle_pre_register_custom_domain(sender, **kwargs):
    """
    Log that a custom domain's registration started.

    :param sender: The signal's sender, the ``register_custom_domain`` task.
    :param kwargs: The signal's arguments, of which ``account_id`` and ``domain_name`` are logged.
    """
    account_id = kwargs.get("account_id")
    domain_name = kwargs.get("domain_name")
    logger.info("account_id: %s, domain_name: %s", account_id, domain_name)


@receiver(post_register_custom_domain, dispatch_uid=module_prefix + ".post_register_custom_domain")
def handle_post_register_custom_domain(sender, **kwargs):
    """
    Log the outcome of a custom domain's registration.

    :param sender: The signal's sender, the ``register_custom_domain`` task.
    :param kwargs: The signal's arguments: ``account_id``, ``domain_name``, ``outcome`` and ``task_id``.
    """
    logger.info(
        "custom domain %s of account %s: %s. task_id: %s",
        kwargs.get("domain_name"),
        kwargs.get("account_id"),
        kwargs.get("outcome", "registered"),
        kwargs.get("task_id"),
    )


@receiver(pre_create_custom_domain_dns_record, dispatch_uid=module_prefix + ".pre_create_custom_domain_dns_record")
def handle_pre_create_custom_domain_dns_record(sender, **kwargs):
    """
    Log the DNS record that is about to be created for a custom domain.

    :param sender: The signal's sender, the ``create_custom_domain_dns_record`` task.
    :param kwargs: The signal's arguments: ``custom_domain_id``, ``record_name``, ``record_type``, ``record_value``,
        ``record_ttl`` and ``task_id``.
    """
    logger.info(
        "creating DNS record %s %s, value %s, ttl %s, for CustomDomain %s task_id: %s",
        kwargs.get("record_type"),
        kwargs.get("record_name"),
        kwargs.get("record_value"),
        kwargs.get("record_ttl"),
        kwargs.get("custom_domain_id"),
        kwargs.get("task_id"),
    )


@receiver(post_create_custom_domain_dns_record, dispatch_uid=module_prefix + ".post_create_custom_domain_dns_record")
def handle_post_create_custom_domain_dns_record(sender, **kwargs):
    """
    Log the DNS record that was created, or found, for a custom domain.

    :param sender: The signal's sender, the ``create_custom_domain_dns_record`` task.
    :param kwargs: The signal's arguments: ``custom_domain_id``, ``record_name``, ``record_type``, ``record_value``,
        ``record_ttl`` and ``task_id``, which is not logged.
    """
    custom_domain_id = kwargs.get("custom_domain_id")
    record_name = kwargs.get("record_name")
    record_type = kwargs.get("record_type")
    record_value = kwargs.get("record_value")
    record_ttl = kwargs.get("record_ttl")
    logger.info(
        "custom_domain_id: %s, record_name: %s, record_type: %s, record_value: %s, record_ttl: %s",
        custom_domain_id,
        record_name,
        record_type,
        record_value,
        record_ttl,
    )


@receiver(pre_verify_custom_domain, dispatch_uid=module_prefix + ".pre_verify_custom_domain")
def handle_pre_verify_custom_domain(sender, **kwargs):
    """
    Log that a custom domain's verification started.

    :param sender: The signal's sender, the ``verify_custom_domain`` task.
    :param kwargs: The signal's arguments: ``domain_name``, ``hosted_zone_id`` and ``task_id``.
    """
    logger.info(
        "verifying %s, DNS zone %s task_id: %s",
        kwargs.get("domain_name"),
        kwargs.get("hosted_zone_id"),
        kwargs.get("task_id"),
    )


@receiver(post_verify_custom_domain, dispatch_uid=module_prefix + ".post_verify_custom_domain")
def handle_post_verify_custom_domain(sender, **kwargs):
    """
    Log whether a custom domain was verified, and if not, the reason, at ERROR level.

    :param sender: The signal's sender, the ``verify_custom_domain`` task.
    :param kwargs: The signal's arguments: ``domain_name``, ``hosted_zone_id``, ``verified``, ``task_id`` and, if
        ``verified`` is False, ``blocker``, the verification step that is incomplete.
    """
    domain_name = kwargs.get("domain_name")
    task_id = kwargs.get("task_id")
    if kwargs.get("verified"):
        logger.info(
            "%s is verified: its DNS is delegated, and its certificate issuer is Ready. task_id %s",
            domain_name,
            task_id,
        )
    else:
        logger.error(
            "domain verification failed for domain %s: %s task_id: %s", domain_name, kwargs.get("blocker"), task_id
        )


@receiver(
    custom_domain_verification_status_changed,
    sender=CustomDomain,
    dispatch_uid=module_prefix + ".custom_domain_verification_status_changed",
)
def handle_custom_domain_verification_status_changed(sender, **kwargs):
    """
    Invalidate the Custom Domain list's cached pages, which show each domain's verification status.

    :param sender: The model class, ``CustomDomain``.
    :param kwargs: The signal's arguments, ``custom_domain_id`` and ``verification_status`` (unused).
    """
    invalidate_listview_cache(CUSTOM_DOMAIN_LISTVIEW_CACHE_KIND)


@receiver(broker_ready, dispatch_uid=module_prefix + ".broker_ready")
def handle_broker_ready(sender, broker: AbstractBroker, **kwargs):
    """
    Log, at DEBUG level, that a manifest broker is ready.

    :param sender: The signal's sender.
    :param broker: The broker that is ready.
    :param kwargs: Other signal arguments (unused).
    """
    logger.debug(
        "%s %s for %s is ready.",
        broker.kind,
        str(broker),
        broker.name,
    )


connect_listview_cache(CUSTOM_DOMAIN_LISTVIEW_CACHE_KIND, *CUSTOM_DOMAIN_LISTVIEW_CACHE_MODELS)
