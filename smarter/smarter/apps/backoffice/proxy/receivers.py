"""
The Django signal receivers of the Proxy app.

- They log the Proxies' requests and refusals.
- They clear the cached Proxies when one changes.
- They serve a Proxy on its custom host, and stop serving it there, when the Proxy or its custom domain changes, by
  queueing the tasks of :mod:`smarter.apps.backoffice.proxy.tasks.custom_host`.
- They delete the API keys that may call only a Proxy that was deleted.
"""

# pylint: disable=W0613

from typing import Optional

from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver
from smarter_types import SAMKinds

from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.signals import (
    custom_domain_verification_status_changed,
    custom_domain_verified,
)
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.lib import logging
from smarter.lib.django.listview_cache import connect_listview_cache
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .caching import invalidate_all_cached_proxies_for_user_profile
from .hosts import invalidate_cached_proxy_by_host
from .models import Proxy
from .signals import broker_ready, proxy_request_completed, proxy_request_failed
from .tasks.queue import queue_delete_custom_host, queue_deploy_custom_host

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.RECEIVER_LOGGING, SmarterWaffleSwitches.PROXY_LOGGING]
)


@receiver(broker_ready)
def log_broker_ready(sender, broker, **kwargs):
    """
    Log when the broker is ready.

    :param sender: The signal's sender.
    :param broker: The Proxy broker.
    """
    logger.debug("%s is ready", broker)


@receiver(proxy_request_completed)
def log_proxy_request_completed(sender, proxy, user_profile, method, path, status, usage, elapsed, **kwargs):
    """
    Log each request that a Proxy forwarded.

    :param sender: The signal's sender.
    :param proxy: The Proxy.
    :param user_profile: The caller's user profile.
    :param method: The HTTP method.
    :param path: The provider API path.
    :param status: The provider's HTTP status code.
    :param usage: The token usage that the response reported.
    :param elapsed: The seconds that the forward took.
    """
    logger.info(
        "Proxy %s: %s %s -> %s in %.2fs, usage %s, for %s",
        proxy.name,
        method,
        path,
        status,
        elapsed,
        usage,
        user_profile,
    )


@receiver(proxy_request_failed)
def log_proxy_request_failed(sender, proxy, user_profile, method, path, error, elapsed, **kwargs):
    """
    Log each request that a Proxy refused, or could not forward.

    :param sender: The signal's sender.
    :param proxy: The Proxy.
    :param user_profile: The caller's user profile.
    :param method: The HTTP method.
    :param path: The provider API path.
    :param error: The error.
    :param elapsed: The seconds until the failure.
    """
    logger.warning(
        "Proxy %s: %s %s refused for %s: %s (%s)",
        proxy.name,
        method,
        path,
        user_profile,
        getattr(error, "code", None),
        error,
    )


@receiver(post_save, sender=Proxy)
@receiver(post_delete, sender=Proxy)
def invalidate_proxy_caches(sender, instance: Proxy, **kwargs):
    """
    Invalidate the owner's cached Proxy lists, which the web console's list view uses.

    A failure is logged as a warning, not raised.

    :param sender: The model class.
    :param instance: The Proxy that was saved or deleted.
    """
    try:
        invalidate_all_cached_proxies_for_user_profile(user_profile=instance.user_profile)
    # pylint: disable=broad-except
    except Exception as e:
        logger.warning(
            "failed to invalidate the cached proxies of %s: %s",
            instance,
            e,
        )


PREVIOUS_CUSTOM_HOST = "_smarter_previous_custom_host"
"""The attribute in which :func:`remember_previous_custom_host` keeps a Proxy's custom host and DNS zone before a save."""


def custom_host_and_zone(proxy: Proxy) -> Optional[tuple[str, str]]:
    """
    Return the custom host at which a Proxy is served, and its custom domain's DNS zone.

    :param proxy: The Proxy.
    :returns: The host and the zone's id, or None if the Proxy has no verified custom domain.
    """
    host = proxy.custom_host
    if not host:
        return None
    zone_id = proxy.custom_domain.aws_hosted_zone_id  # type: ignore[union-attr]
    return host, zone_id


@receiver(pre_save, sender=Proxy)
def remember_previous_custom_host(sender, instance: Proxy, **kwargs):
    """
    Remember the custom host that a Proxy had before it is saved, which a rename or another domain takes away.

    :param sender: The model class.
    :param instance: The Proxy about to be saved.
    """
    previous = None
    if instance.pk:
        saved = Proxy.objects.filter(pk=instance.pk).select_related("custom_domain").first()
        if saved is not None:
            previous = custom_host_and_zone(saved)
    setattr(instance, PREVIOUS_CUSTOM_HOST, previous)


@receiver(post_save, sender=Proxy)
def serve_proxy_on_its_custom_host(sender, instance: Proxy, **kwargs):
    """
    Serve a saved Proxy on its custom host, and stop serving it on the one that it had, if that changed.

    Nothing is queued when the custom host didn't change, e.g. when only the Proxy's timeout did. The host's cached
    resolution is forgotten either way, so that the Proxy answers on it, or no longer does, at once.

    :param sender: The model class.
    :param instance: The Proxy that was saved.
    """
    previous = getattr(instance, PREVIOUS_CUSTOM_HOST, None)
    current = custom_host_and_zone(instance)
    if previous is not None:
        previous_host = previous[0]
        invalidate_cached_proxy_by_host(previous_host)
    invalidate_cached_proxy_by_host(instance.custom_host_name)
    if previous == current:
        return
    if previous is not None:
        previous_host, previous_zone_id = previous
        logger.info("Proxy %s is no longer served on %s", instance.name, previous_host)
        queue_delete_custom_host(previous_host, previous_zone_id)
    if current is not None:
        logger.info("Proxy %s is served on %s", instance.name, current[0])
        queue_deploy_custom_host(instance)


@receiver(post_delete, sender=Proxy)
def stop_serving_deleted_proxy(sender, instance: Proxy, **kwargs):
    """
    Stop serving a deleted Proxy on its custom host, if it had one.

    :param sender: The model class.
    :param instance: The Proxy that was deleted.
    """
    try:
        host_name = instance.custom_host_name
        current = custom_host_and_zone(instance)
    except CustomDomain.DoesNotExist:
        # its custom domain was deleted with it, e.g. with their owner, and the domain's hosts with the domain.
        return
    invalidate_cached_proxy_by_host(host_name)
    if current is None:
        return
    host, zone_id = current
    logger.info("Proxy %s was deleted, so it is no longer served on %s", instance.name, host)
    queue_delete_custom_host(host, zone_id)


@receiver(post_delete, sender=Proxy)
def delete_scoped_api_keys(sender, instance: Proxy, **kwargs):
    """
    Delete the Smarter API keys that may call only the deleted Proxy, which no longer authenticate anything.

    :param sender: The model class.
    :param instance: The Proxy that was deleted.
    """
    scoped_keys = SmarterAuthToken.objects.filter(resource_scope=instance.record_locator)
    for api_key in scoped_keys:
        logger.info("Proxy %s was deleted, so its API key %s is too", instance.name, api_key.key_id)
        api_key.delete()


@receiver(custom_domain_verified, dispatch_uid=__name__ + ".serve_proxies_on_verified_domain")
def serve_proxies_on_verified_domain(sender, custom_domain_id: int, **kwargs):
    """
    Serve each Proxy of a custom domain that was just verified on its custom host.

    :param sender: The signal's sender, the verification task.
    :param custom_domain_id: The id of the verified CustomDomain.
    """
    proxies = Proxy.objects.filter(custom_domain_id=custom_domain_id).select_related("custom_domain")
    for proxy in proxies:
        invalidate_cached_proxy_by_host(proxy.custom_host_name)
        queue_deploy_custom_host(proxy)


@receiver(
    custom_domain_verification_status_changed,
    dispatch_uid=__name__ + ".forget_proxy_hosts_of_domain",
)
def forget_proxy_hosts_of_domain(sender, custom_domain_id: int, **kwargs):
    """
    Forget the cached resolution of the custom hosts of a custom domain's Proxies, whose answer its status changes.

    :param sender: The signal's sender.
    :param custom_domain_id: The id of the CustomDomain.
    """
    proxies = Proxy.objects.filter(custom_domain_id=custom_domain_id).select_related("custom_domain")
    for proxy in proxies:
        invalidate_cached_proxy_by_host(proxy.custom_host_name)


# the list view's cached pages are stale when the resources that it shows change. See smarter.apps.core.account.api.web.listview.
connect_listview_cache(
    "Proxy",
    "proxy.Proxy",
    "provider.Provider",
    "secret.Secret",
    "customdomain.CustomDomain",
    "proxy.ProxyGuardrails",
)
# the Secret list shows whether a Secret is in use, which depends on this app's resources.
connect_listview_cache(SAMKinds.SECRET.value, "proxy.Proxy")
