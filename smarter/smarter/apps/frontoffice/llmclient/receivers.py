"""
The signal receivers of the llmclient app: what else must happen when an LLMClient is saved, deployed or called.

An LLMClient can be changed in the web console, with a manifest, by ``manage.py`` or in the Django admin. The receivers
are connected to signals, so that its DNS records, its ingress and the caches follow every change, whichever code made
it. The app's ``ready()`` imports the module, which connects them.

**What it provides**

- **Deployment**: :func:`handle_llmclient_deploy`, :func:`handle_llmclient_undeploy`, :func:`handle_llmclient_deployed`,
  :func:`handle_custom_domain_verified`, :func:`serve_llmclient_on_its_custom_host` and :func:`llmclient_deleted` queue
  the Celery tasks that create and delete the DNS records and ingresses.
- **Records of use**: :func:`handle_llmclient_called` queues the task that records a request to an LLMClient.
- **Caches**: :func:`llmclient_saved`, :func:`llmclient_deleted`, :func:`llmclient_tools_changed` and
  :func:`handle_custom_domain_verification_status_changed` invalidate the cached host lookups, tool counts and list
  pages. The calls of ``connect_listview_cache()`` at the end of the module do the same for the lists of LLMClients, API
  keys and custom domains.
- **The log**: the other receivers log the progress and the result of the tasks in
  :mod:`smarter.apps.frontoffice.llmclient.tasks`.

**Rules**

- A receiver queues a task with a function of :mod:`smarter.apps.frontoffice.llmclient.tasks.queue`, which waits for the
  current transaction to commit.
- A request contains the user's prompt, and a session key gives access to a session. The receivers log neither: only the
  number of messages, and a masked key.
"""

# pylint: disable=W0613,C0115
from typing import Optional

from django.db.models.signals import post_delete, post_save, pre_delete, pre_save
from django.dispatch import receiver

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.llmtool.signals import plugin_deleting
from smarter.apps.core.customdomain.const import CUSTOM_DOMAIN_LISTVIEW_CACHE_KIND
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.signals import (
    custom_domain_verification_status_changed,
    custom_domain_verified,
)
from smarter.apps.core.drf.const import API_KEY_LISTVIEW_CACHE_KIND
from smarter.apps.core.manifest.broker import AbstractBroker
from smarter.common.const import SMARTER_CHAT_SESSION_KEY_NAME
from smarter.common.utils import mask_identifier
from smarter.lib import json, logging
from smarter.lib.django.listview_cache import (
    connect_listview_cache,
    invalidate_listview_cache,
)
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .const import LLMCLIENT_LISTVIEW_CACHE_KIND, LLMCLIENT_LISTVIEW_CACHE_MODELS
from .models import (
    LLMClient,
    LLMClientAPIKey,
    LLMClientExtensions,
    LLMClientMCPClients,
    LLMClientPlugin,
    LLMClientRequests,
    LLMClientVectorsearches,
    invalidate_cached_llmclient_by_hosts,
)
from .models.utils import invalidate_cached_llmclient_tool_counts
from .signals import (
    broker_ready,
    llmclient_called,
    llmclient_deploy,
    llmclient_deploy_failed,
    llmclient_deploy_status_changed,
    llmclient_deployed,
    llmclient_dns_failed,
    llmclient_dns_verification_initiated,
    llmclient_dns_verification_status_changed,
    llmclient_dns_verified,
    llmclient_undeploy,
    post_create_llmclient_request,
    post_delete_default_api,
    post_deploy_custom_api,
    post_deploy_default_api,
    post_destroy_domain_A_record,
    post_undeploy_default_api,
    post_verify_domain,
    pre_create_llmclient_request,
    pre_delete_default_api,
    pre_deploy_custom_api,
    pre_deploy_default_api,
    pre_destroy_domain_A_record,
    pre_undeploy_default_api,
    pre_verify_domain,
)
from .tasks.queue import (
    queue_delete_custom_api,
    queue_delete_default_api,
    queue_deploy_custom_api,
    queue_deploy_default_api,
    queue_llmclient_request,
    queue_undeploy_default_api,
)

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.RECEIVER_LOGGING, SmarterWaffleSwitches.LLM_CLIENT_LOGGING]
)

module_prefix = __name__
"""The module's dotted name, with which some receivers begin their ``dispatch_uid`` to make it unique."""


@receiver(plugin_deleting, dispatch_uid=module_prefix + ".plugin_deleting")
def handle_plugin_deleting(sender, plugin, plugin_meta: PluginMeta, **kwargs):
    """
    Log that a plugin is being deleted.

    :param sender: The plugin's class.
    :param plugin: The plugin.
    :param plugin_meta: The plugin's metadata, whose name is logged.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info(
        "%s is being deleted. Pruning its usage records.",
        plugin_meta.name,
    )


@receiver(llmclient_deploy_failed, dispatch_uid="llmclient_deploy_failed")
def handle_llmclient_deploy_failed(sender, **kwargs):
    """
    Log that an LLMClient could not be deployed, and why.

    ``LLMClient.save()`` also sends the signal, with ``llmclient`` only. The message then contains the LLMClient's name,
    and says that its DNS verification failed.

    :param sender: The ``deploy_default_api`` task, or the LLMClient model.
    :param kwargs: The arguments of :data:`~smarter.apps.frontoffice.llmclient.signals.llmclient_deploy_failed`, of
        which ``name``, ``llmclient_id``, ``reason`` and ``task_id`` are logged.
    """
    llmclient: Optional[LLMClient] = kwargs.get("llmclient")
    name = kwargs.get("name") or kwargs.get("llmclient_id")
    if name is None and llmclient is not None:
        name = llmclient.name
    reason = kwargs.get("reason") or "its DNS verification failed"
    logger.error("cannot deploy llmclient %s: %s. task_id: %s", name, reason, kwargs.get("task_id"))


@receiver(post_save, sender=LLMClient)
def llmclient_saved(sender, instance: LLMClient, created: bool, **kwargs):
    """
    Invalidate the LLMClient's cached host lookups, and log that it was created or updated.

    :param sender: The LLMClient model.
    :param instance: The LLMClient.
    :param created: True if the LLMClient is new.
    :param kwargs: Additional signal arguments, which are ignored.
    """

    # its hosts may have changed, e.g. when it is renamed.
    invalidate_cached_llmclient_by_hosts(instance)
    logger.info("%s %s", "created" if created else "updated", instance.url)


PREVIOUS_CUSTOM_HOST = "_smarter_previous_custom_host"
"""The attribute in which :func:`remember_previous_custom_host` keeps an LLMClient's custom host before a save."""

CUSTOM_HOST_FIELDS = frozenset({"name", "custom_domain", "custom_domain_id", "deployed"})
"""The fields of an LLMClient that determine whether, and at which custom host, it is served."""


def custom_host_and_zone(llmclient: LLMClient) -> Optional[tuple[str, str]]:
    """
    Return an LLMClient's custom host, and its custom domain's DNS zone.

    :param llmclient: The LLMClient.
    :returns: The host and the zone's id, or None if the LLMClient has no verified custom domain.
    """
    custom_host = llmclient.custom_host
    if not custom_host:
        return None
    zone_id = llmclient.custom_domain.aws_hosted_zone_id or ""  # type: ignore[union-attr]
    return custom_host, zone_id


@receiver(pre_save, sender=LLMClient)
def remember_previous_custom_host(sender, instance: LLMClient, update_fields=None, **kwargs):
    """
    Remember the custom host of an LLMClient, and whether it was deployed, before it is saved.

    Nothing is remembered for a new LLMClient, or for a save of other fields only, neither of which can take away a
    custom host.

    :param sender: The LLMClient model.
    :param instance: The LLMClient that is about to be saved.
    :param update_fields: The names of the fields to save, or None if all are saved.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    setattr(instance, PREVIOUS_CUSTOM_HOST, None)
    if instance.pk is None:
        return
    if update_fields is not None and CUSTOM_HOST_FIELDS.isdisjoint(update_fields):
        return
    saved = LLMClient.objects.filter(pk=instance.pk).select_related("custom_domain").first()
    if saved is not None:
        setattr(instance, PREVIOUS_CUSTOM_HOST, (custom_host_and_zone(saved), saved.deployed))


@receiver(post_save, sender=LLMClient)
def serve_llmclient_on_its_custom_host(sender, instance: LLMClient, **kwargs):
    """
    Serve a deployed LLMClient on its new custom host, and stop serving it on the one that it had.

    The custom host changes when the LLMClient is renamed, or its custom domain is attached, replaced or detached. The
    resources of the previous host are then deleted. An LLMClient that is undeployed loses only the DNS record, as its
    default host does, so that it can be deployed again without a new certificate. An LLMClient that is being deployed
    is served on its custom host by :func:`handle_llmclient_deployed`, once its default host is ready.

    :param sender: The LLMClient model.
    :param instance: The LLMClient that was saved.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    remembered = getattr(instance, PREVIOUS_CUSTOM_HOST, None)
    if remembered is None:
        return
    setattr(instance, PREVIOUS_CUSTOM_HOST, None)
    previous, was_deployed = remembered
    current = custom_host_and_zone(instance)
    if previous == current:
        if current is not None and was_deployed and not instance.deployed:
            custom_host, zone_id = current
            logger.info("LLMClient %s was undeployed from %s", instance.name, custom_host)
            queue_delete_custom_api(custom_host, zone_id, keep_ingress=True)
        return
    if previous is not None:
        previous_host, previous_zone_id = previous
        logger.info("LLMClient %s is no longer served on %s", instance.name, previous_host)
        queue_delete_custom_api(previous_host, previous_zone_id)
    if was_deployed:
        queue_deploy_custom_api(instance)


@receiver(pre_delete, sender=LLMClient)
def llmclient_deleted(sender, instance: LLMClient, **kwargs):
    """
    Invalidate the LLMClient's cached host lookups, and queue the deletion of its DNS records and ingresses.

    The signal is sent before the deletion, while the LLMClient's account and host can still be read. The task is queued
    when the transaction commits, so a deletion that is rolled back deletes no resources.

    :param sender: The LLMClient model.
    :param instance: The LLMClient that is about to be deleted.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    llmclient: LLMClient = instance
    logger.info("%s", instance.url)
    invalidate_cached_llmclient_by_hosts(llmclient)
    queue_delete_default_api(llmclient)
    custom = custom_host_and_zone(llmclient)
    if custom is not None:
        custom_host, zone_id = custom
        queue_delete_custom_api(custom_host, zone_id)


def llmclient_tools_changed(sender, instance, **kwargs):
    """
    Invalidate an LLMClient's cached tool counts when a tool is added to it or removed from it.

    The module connects it to the ``post_save`` and ``post_delete`` signals of the models that link an LLMClient to a
    plugin, an Extension, an MCPClient or a Vectorsearch. See
    :func:`smarter.apps.frontoffice.llmclient.models.utils.get_cached_llmclient_tool_counts`.

    :param sender: The model of the link.
    :param instance: The link, whose ``llmclient_id`` identifies the LLMClient.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    invalidate_cached_llmclient_tool_counts(getattr(instance, "llmclient_id", None))


for _tool_link in (LLMClientPlugin, LLMClientExtensions, LLMClientMCPClients, LLMClientVectorsearches):
    post_save.connect(
        llmclient_tools_changed, sender=_tool_link, dispatch_uid=f"{module_prefix}.{_tool_link.__name__}.post_save"
    )
    post_delete.connect(
        llmclient_tools_changed, sender=_tool_link, dispatch_uid=f"{module_prefix}.{_tool_link.__name__}.post_delete"
    )


@receiver(pre_delete, sender=LLMClientPlugin)
def llmclient_plugin_deleted(sender, instance: LLMClientPlugin, **kwargs):
    """
    Log that a plugin is about to be removed from an LLMClient.

    :param sender: The LLMClientPlugin model.
    :param instance: The link between the LLMClient and the plugin.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info("deleting plugin %s for llmclient %s", instance.plugin_meta, instance.llmclient)


@receiver(post_save, sender=LLMClientAPIKey)
def llmclient_api_key_saved(sender, instance: LLMClientAPIKey, created: bool, **kwargs):
    """
    Log that an API key was assigned to an LLMClient, or that the assignment was updated.

    The log shows the key's string form, in which the username and the digest are masked.

    :param sender: The LLMClientAPIKey model.
    :param instance: The link between the LLMClient and the API key.
    :param created: True if the link is new.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    if created:
        logger.info("created %s", instance.api_key)
    else:
        logger.info("updated %s", instance.api_key)


@receiver(post_save, sender=LLMClientPlugin)
def llmclient_plugin_saved(sender, instance: LLMClientPlugin, created: bool, **kwargs):
    """
    Log the name of a plugin that was added to an LLMClient, or whose link was updated.

    :param sender: The LLMClientPlugin model.
    :param instance: The link between the LLMClient and the plugin.
    :param created: True if the link is new.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    if created:
        logger.info("created %s", instance.plugin_meta.name)
    else:
        logger.info("updated %s", instance.plugin_meta.name)


@receiver(post_save, sender=LLMClientExtensions)
def llmclient_extensions_saved(sender, instance: LLMClientExtensions, created: bool, **kwargs):
    """
    Log the slug of an Extension that was added to an LLMClient, or whose link was updated.

    :param sender: The LLMClientExtensions model.
    :param instance: The link between the LLMClient and the Extension.
    :param created: True if the link is new.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    if created:
        logger.info("created %s", instance.extension.slug)
    else:
        logger.info("updated %s", instance.extension.slug)


@receiver(post_save, sender=LLMClientRequests)
def llmclient_requests_saved(sender, instance: LLMClientRequests, created: bool, **kwargs):
    """
    Log that a request to an LLMClient was recorded, with its masked session key.

    :param sender: The LLMClientRequests model.
    :param instance: The record of the request.
    :param created: True if the record is new.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    if created:
        logger.info("created session %s", mask_identifier(instance.session_key))
    else:
        logger.info("updated session %s", mask_identifier(instance.session_key))


###############################################################################
# Custom Signal handlers for LLMClient deployment and DNS verification status changes
###############################################################################


@receiver(llmclient_deploy_status_changed, dispatch_uid="llmclient_deploy_status_changed")
def handle_llmclient_deploy_status_changed(sender, **kwargs):
    """
    Log an LLMClient's URL and its new DNS verification status.

    :param sender: The LLMClient model.
    :param kwargs: The signal's arguments, of which ``llmclient`` is used.
    """

    llmclient: Optional[LLMClient] = kwargs.get("llmclient")
    logger.info(
        "%s: %s",
        llmclient.url if llmclient else "No llmclient instance provided",
        llmclient.dns_verification_status if llmclient else "N/A",
    )


@receiver(llmclient_undeploy, dispatch_uid="llmclient_undeploy")
def handle_llmclient_undeploy(sender, llmclient: Optional[LLMClient] = None, **kwargs):
    """
    Queue the task that removes an LLMClient from its default host.

    See :func:`~smarter.apps.frontoffice.llmclient.tasks.queue.queue_undeploy_default_api`.

    :param sender: The LLMClient model.
    :param llmclient: The LLMClient to undeploy. If it is None, a warning is logged, and nothing is queued.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    if not llmclient:
        logger.warning("no llmclient instance provided. Nothing to undeploy.")
        return
    logger.info("undeploying llmclient %s", llmclient)
    queue_undeploy_default_api(llmclient)


@receiver(llmclient_deploy, dispatch_uid="llmclient_deploy")
def handle_llmclient_deploy(sender, **kwargs):
    """
    Queue the task that deploys an LLMClient on its default host.

    If the signal has no LLMClient, a warning is logged, and nothing is queued. See
    :func:`~smarter.apps.frontoffice.llmclient.tasks.queue.queue_deploy_default_api`.

    :param sender: The LLMClient model.
    :param kwargs: The signal's arguments, of which ``llmclient`` is used.
    """
    llmclient: Optional[LLMClient] = kwargs.get("llmclient")
    if not llmclient:
        logger.warning("no llmclient instance provided. Nothing to deploy.")
        return
    logger.info("deploying llmclient %s", llmclient.hostname)
    queue_deploy_default_api(llmclient)


@receiver(llmclient_deployed, dispatch_uid="llmclient_deployed")
def handle_llmclient_deployed(sender, **kwargs):
    """
    Log that an LLMClient was deployed, and queue its deployment on its custom host, if it has one.

    :param sender: The ``deploy_default_api`` task.
    :param kwargs: The signal's arguments: ``llmclient``, the deployed LLMClient, and ``task_id``.
    """
    llmclient: Optional[LLMClient] = kwargs.get("llmclient")
    if not llmclient:
        logger.warning("no llmclient instance provided.")
        return
    logger.info(
        "LLMClient %s has been deployed to %s task_id: %s",
        llmclient.name,
        llmclient.default_host,
        kwargs.get("task_id"),
    )
    # an llmclient with a verified custom domain is also served on its custom host.
    queued = queue_deploy_custom_api(llmclient)
    if queued:
        logger.info("deploying llmclient %s on %s", llmclient.name, llmclient.custom_host)


@receiver(llmclient_dns_verification_status_changed, dispatch_uid="llmclient_dns_verification_status_changed")
def handle_llmclient_dns_verification_status_changed(sender, **kwargs):
    """
    Log an LLMClient's host and its new DNS verification status.

    :param sender: The LLMClient model.
    :param kwargs: The signal's arguments, of which ``llmclient`` is used.
    """

    llmclient: Optional[LLMClient] = kwargs.get("llmclient")
    logger.info(
        "%s: %s",
        llmclient.hostname if llmclient else "No llmclient instance provided",
        llmclient.dns_verification_status if llmclient else "N/A",
    )


@receiver(llmclient_dns_verification_initiated, dispatch_uid="llmclient_dns_verification_initiated")
def handle_llmclient_dns_verification_initiated(sender, **kwargs):
    """
    Log the host of an LLMClient whose DNS verification has started.

    :param sender: The ``check_domain`` function, or the LLMClient model.
    :param kwargs: The signal's arguments, of which ``llmclient`` is used.
    """

    llmclient: Optional[LLMClient] = kwargs.get("llmclient")
    logger.info("%s", llmclient.hostname if llmclient else "No llmclient instance provided")


def _signal_domain_name(signal_arguments: SmarterDictType) -> Optional[str]:
    """
    Return the domain that a DNS signal is about.

    :param signal_arguments: The signal's arguments, of which ``domain_name`` and ``llmclient`` are used.
    :returns: The domain, or else the default host of the LLMClient. None if the signal has neither.
    """
    domain_name = signal_arguments.get("domain_name")
    llmclient: Optional[LLMClient] = signal_arguments.get("llmclient")
    if domain_name is None and llmclient is not None:
        return llmclient.default_host
    return domain_name


@receiver(llmclient_dns_verified, dispatch_uid="llmclient_dns_verified")
def handle_llmclient_dns_verified(sender, **kwargs):
    """
    Log that a domain resolves, and the values of its DNS record.

    ``LLMClient.save()`` also sends the signal, with ``llmclient`` only. The message then contains its default
    host.

    :param sender: The ``check_domain`` function, or the LLMClient model.
    :param kwargs: The arguments of :data:`~smarter.apps.frontoffice.llmclient.signals.llmclient_dns_verified`, of which
        ``domain_name``, ``record_type``, ``addresses`` and ``task_id`` are logged.
    """
    logger.info(
        "resolved domain %s to %s records %s task_id: %s",
        _signal_domain_name(kwargs),
        kwargs.get("record_type"),
        kwargs.get("addresses"),
        kwargs.get("task_id"),
    )


@receiver(llmclient_dns_failed, dispatch_uid="llmclient_dns_failed")
def handle_llmclient_dns_failed(sender, **kwargs):
    """
    Log that a domain could not be verified, and why.

    ``LLMClient.save()`` also sends the signal, with ``llmclient`` only. The message then contains its default
    host.

    :param sender: The ``check_domain`` function, or the LLMClient model.
    :param kwargs: The arguments of :data:`~smarter.apps.frontoffice.llmclient.signals.llmclient_dns_failed`, of which
        ``domain_name``, ``reason`` and ``task_id`` are logged.
    """
    logger.warning(
        "unable to verify domain %s: %s. task_id: %s",
        _signal_domain_name(kwargs),
        kwargs.get("reason") or "its status was set to Failed",
        kwargs.get("task_id"),
    )


@receiver(llmclient_called, dispatch_uid="llmclient_called")
def handle_llmclient_called(sender, **kwargs):
    """
    Log a request to an LLMClient, and queue the task that records it.

    The view sends the signal for a ``POST`` only.
    :func:`~smarter.apps.frontoffice.llmclient.tasks.queue.queue_llmclient_request` queues nothing for a request without
    a body. A missing LLMClient is a programming error, and is logged at ERROR.

    :param sender: The view that received the request.
    :param kwargs: The arguments of :data:`~smarter.apps.frontoffice.llmclient.signals.llmclient_called`, of which
        ``llmclient`` and ``data``, the request's body, are used.
    """

    llmclient: Optional[LLMClient] = kwargs.get("llmclient")
    if not llmclient:
        logger.error("No llmclient instance provided.")
        return
    logger.info("%s", llmclient.hostname)
    queue_llmclient_request(llmclient, kwargs.get("data"))


###############################################################################
# custom task receivers
###############################################################################


@receiver(pre_create_llmclient_request, dispatch_uid="pre_create_llmclient_request")
def handle_pre_create_llmclient_request(sender, **kwargs):
    """
    Log, at DEBUG, that a request to an LLMClient is about to be recorded.

    The request contains the user's prompt, which is personal data, so only the number of messages and the masked
    session key are logged.

    :param sender: The ``create_llmclient_request`` task.
    :param kwargs: The signal's arguments: ``llmclient_id``, ``request_data`` and ``task_id``.
    """
    request_data = kwargs.get("request_data")
    request_data = json.loads(request_data) if isinstance(request_data, str) else request_data
    messages = None
    session_key = None
    if isinstance(request_data, dict):
        messages = request_data.get("messages")
        session_key = request_data.get(SMARTER_CHAT_SESSION_KEY_NAME)
    logger.debug(
        "llmclient %s task_id: %s received %s message(s) for session %s",
        kwargs.get("llmclient_id"),
        kwargs.get("task_id"),
        len(messages or []),
        mask_identifier(session_key),
    )


@receiver(post_create_llmclient_request, dispatch_uid="post_create_llmclient_request")
def handle_post_create_llmclient_request(sender, **kwargs):
    """
    Log, at DEBUG, that a request to an LLMClient was recorded, with its masked session key.

    :param sender: The ``create_llmclient_request`` task.
    :param kwargs: The signal's arguments, of which ``llmclient_id`` and ``request_data`` are used.
    """
    llmclient_id = kwargs.get("llmclient_id")
    request_data = kwargs.get("request_data")
    request_data = json.loads(request_data) if isinstance(request_data, str) else request_data
    session_key = request_data.get(SMARTER_CHAT_SESSION_KEY_NAME) if isinstance(request_data, dict) else None
    logger.debug(
        "llmclient_id: %s, session_key: %s",
        llmclient_id,
        mask_identifier(session_key),
    )


@receiver(pre_verify_domain, dispatch_uid="pre_verify_domain")
def handle_pre_verify_domain(sender, **kwargs):
    """
    Log that the verification of a domain has started.

    :param sender: The ``check_domain`` function.
    :param kwargs: The signal's arguments: ``domain_name``, ``record_type`` and ``task_id``.
    """
    logger.info(
        "verifying domain %s, %s record, task_id: %s",
        kwargs.get("domain_name"),
        kwargs.get("record_type"),
        kwargs.get("task_id"),
    )


@receiver(post_verify_domain, dispatch_uid="post_verify_domain")
def handle_post_verify_domain(sender, **kwargs):
    """
    Log whether a domain was verified: at INFO if it was, and otherwise at ERROR.

    :param sender: The ``check_domain`` function.
    :param kwargs: The arguments of :data:`~smarter.apps.frontoffice.llmclient.signals.post_verify_domain`. The domain
        is considered verified unless ``verified`` is False.
    """
    domain_name = kwargs.get("domain_name")
    task_id = kwargs.get("task_id")
    verified = kwargs.get("verified")
    if verified is False:
        attempts = kwargs.get("attempts")
        if attempts:
            logger.error("unable to verify domain %s after %s attempts task_id: %s", domain_name, attempts, task_id)
        else:
            logger.error("unable to verify domain %s task_id: %s", domain_name, task_id)
        return
    logger.info("verified domain %s, %s record, task_id: %s", domain_name, kwargs.get("record_type"), task_id)


@receiver(pre_destroy_domain_A_record, dispatch_uid="pre_destroy_domain_A_record")
def handle_pre_destroy_domain_A_record(sender, **kwargs):
    """
    Log that the A record of a host is about to be deleted.

    :param sender: The ``destroy_domain_A_record`` task.
    :param kwargs: The signal's arguments: ``hostname``, ``api_host_domain`` and ``task_id``.
    """
    hostname = kwargs.get("hostname")
    api_host_domain = kwargs.get("api_host_domain")
    task_id = kwargs.get("task_id")
    logger.info("hostname: %s, api_host_domain: %s, task_id: %s", hostname, api_host_domain, task_id)


@receiver(post_destroy_domain_A_record, dispatch_uid="post_destroy_domain_A_record")
def handle_post_destroy_domain_A_record(sender, **kwargs):
    """
    Log that the deletion of a host's A record has ended.

    :param sender: The ``destroy_domain_A_record`` task.
    :param kwargs: The signal's arguments: ``hostname``, ``api_host_domain`` and ``task_id``.
    """
    hostname = kwargs.get("hostname")
    api_host_domain = kwargs.get("api_host_domain")
    task_id = kwargs.get("task_id")
    logger.info("hostname: %s, api_host_domain: %s, task_id: %s", hostname, api_host_domain, task_id)


@receiver(pre_deploy_default_api, dispatch_uid="pre_deploy_default_api")
def handle_pre_deploy_default_api(sender, **kwargs):
    """
    Log that the deployment of an LLMClient on its default host has started.

    :param sender: The ``deploy_default_api`` task.
    :param kwargs: The signal's arguments: ``llmclient_id``, ``with_domain_verification`` and ``task_id``.
    """
    logger.info(
        "deploying llmclient %s, with domain verification: %s task_id: %s",
        kwargs.get("llmclient_id"),
        kwargs.get("with_domain_verification"),
        kwargs.get("task_id"),
    )


@receiver(post_deploy_default_api, dispatch_uid="post_deploy_default_api")
def handle_post_deploy_default_api(sender, **kwargs):
    """
    Log the outcome of an LLMClient's deployment on its default host.

    A failed deployment usually sends no ``outcome``. The message then only says that the task finished, and
    :func:`handle_llmclient_deploy_failed` logs the reason.

    :param sender: The ``deploy_default_api`` task.
    :param kwargs: The signal's arguments, of which ``llmclient_id``, ``outcome`` and ``task_id`` are logged.
    """
    logger.info(
        "llmclient %s: %s. task_id: %s",
        kwargs.get("llmclient_id"),
        kwargs.get("outcome", "the deployment task finished"),
        kwargs.get("task_id"),
    )


@receiver(pre_undeploy_default_api, dispatch_uid="pre_undeploy_default_api")
def handle_pre_undeploy_default_api(sender, **kwargs):
    """
    Log that the removal of an LLMClient from its default host has started.

    :param sender: The ``undeploy_default_api`` task.
    :param kwargs: The signal's arguments: ``llmclient_id`` and ``task_id``.
    """
    logger.info("undeploying llmclient %s task_id: %s", kwargs.get("llmclient_id"), kwargs.get("task_id"))


@receiver(post_undeploy_default_api, dispatch_uid="post_undeploy_default_api")
def handle_post_undeploy_default_api(sender, **kwargs):
    """
    Log the outcome of the removal of an LLMClient from its default host, at ERROR if it failed.

    :param sender: The ``undeploy_default_api`` task.
    :param kwargs: The signal's arguments: ``llmclient_id``, ``success``, which is False on failure, ``outcome`` and
        ``task_id``.
    """
    llmclient_id = kwargs.get("llmclient_id")
    outcome = kwargs.get("outcome", "undeployed")
    task_id = kwargs.get("task_id")
    if kwargs.get("success") is False:
        logger.error("cannot undeploy llmclient %s: %s. task_id: %s", llmclient_id, outcome, task_id)
        return
    logger.info("llmclient %s: %s. task_id: %s", llmclient_id, outcome, task_id)


@receiver(pre_delete_default_api, dispatch_uid="pre_delete_default_api")
def handle_pre_delete_default_api(sender, **kwargs):
    """
    Log that the DNS record and the ingress of a deleted LLMClient are about to be deleted.

    :param sender: The ``delete_default_api`` task.
    :param kwargs: The signal's arguments: ``url``, ``name``, ``account_number`` and ``task_id``.
    """
    logger.info(
        "deleting the default api %s of llmclient %s, account %s task_id: %s",
        kwargs.get("url"),
        kwargs.get("name"),
        kwargs.get("account_number"),
        kwargs.get("task_id"),
    )


@receiver(post_delete_default_api, dispatch_uid="post_delete_default_api")
def handle_post_delete_default_api(sender, **kwargs):
    """
    Log that the task that deletes the DNS record and the ingress of an LLMClient has ended.

    :param sender: The ``delete_default_api`` task.
    :param kwargs: The signal's arguments: ``url``, ``name``, ``account_number`` and ``task_id``.
    """
    url = kwargs.get("url")
    account_number = kwargs.get("account_number")
    name = kwargs.get("name")
    task_id = kwargs.get("task_id")
    logger.info("url: %s, account_number: %s, name: %s, task_id: %s", url, account_number, name, task_id)


@receiver(pre_deploy_custom_api, dispatch_uid="pre_deploy_custom_api")
def handle_pre_deploy_custom_api(sender, **kwargs):
    """
    Log that the deployment of an LLMClient on its custom host has started.

    :param sender: The ``deploy_custom_api`` task.
    :param kwargs: The signal's arguments: ``llmclient_id``, ``name``, ``custom_host`` and ``task_id``.
    """
    logger.info(
        "deploying llmclient %s on %s task_id: %s",
        kwargs.get("name") or kwargs.get("llmclient_id"),
        kwargs.get("custom_host"),
        kwargs.get("task_id"),
    )


@receiver(post_deploy_custom_api, dispatch_uid="post_deploy_custom_api")
def handle_post_deploy_custom_api(sender, **kwargs):
    """
    Log that an LLMClient was deployed on its custom host.

    :param sender: The ``deploy_custom_api`` task.
    :param kwargs: The signal's arguments: ``llmclient_id`` and ``task_id``.
    """
    llmclient_id = kwargs.get("llmclient_id")
    task_id = kwargs.get("task_id")
    logger.info("llmclient_id: %s, task_id: %s", llmclient_id, task_id)


@receiver(custom_domain_verified, dispatch_uid=module_prefix + ".custom_domain_verified")
def handle_custom_domain_verified(sender, custom_domain_id: int, **kwargs):
    """
    Deploy the LLMClient that uses a custom domain on its custom host, once the domain is verified.

    ``LLMClient.custom_domain`` is a one-to-one relation, so a domain belongs to at most one LLMClient.
    :func:`~smarter.apps.frontoffice.llmclient.tasks.queue.queue_deploy_custom_api` queues nothing for an LLMClient that
    is not deployed.

    :param sender: The ``verify_custom_domain`` task.
    :param custom_domain_id: The id of the verified CustomDomain.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    llmclient = LLMClient.objects.filter(custom_domain_id=custom_domain_id).first()
    if llmclient is None:
        logger.debug("no LLMClient uses CustomDomain %s.", custom_domain_id)
        return
    queue_deploy_custom_api(llmclient)


@receiver(
    custom_domain_verification_status_changed,
    sender=CustomDomain,
    dispatch_uid=module_prefix + ".custom_domain_verification_status_changed",
)
def handle_custom_domain_verification_status_changed(sender, **kwargs):
    """
    Invalidate the cached pages of the LLMClient list, which show the status of each LLMClient's custom domain.

    :param sender: The CustomDomain model.
    :param kwargs: The signal's arguments, which are ignored.
    """
    invalidate_listview_cache(LLMCLIENT_LISTVIEW_CACHE_KIND)


@receiver(broker_ready, dispatch_uid="broker_ready")
def handle_broker_ready(sender, broker: AbstractBroker, **kwargs):
    """
    Log, at DEBUG, that an LLMClient manifest broker is ready to process commands.

    :param sender: The broker's class.
    :param broker: The broker.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.debug(
        "%s %s for %s is ready.",
        broker.kind,
        str(broker),
        broker.name,
    )


connect_listview_cache(LLMCLIENT_LISTVIEW_CACHE_KIND, *LLMCLIENT_LISTVIEW_CACHE_MODELS)
# the API key list shows the LLMClients that require a key, and the Custom Domain list those that use a domain.
connect_listview_cache(API_KEY_LISTVIEW_CACHE_KIND, "llmclient.LLMClientAPIKey")
connect_listview_cache(CUSTOM_DOMAIN_LISTVIEW_CACHE_KIND, "llmclient.LLMClient")
