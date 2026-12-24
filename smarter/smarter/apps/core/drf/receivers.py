# pylint: disable=unused-argument
"""Django signal receivers of API keys (SmarterAuthToken).

Token authentication's signals are logged by :mod:`smarter.apps.core.platform.receivers`, with the signals' other receivers.
"""

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.listview_cache import connect_listview_cache

from .models import SmarterAuthToken, invalidate_cached_auth_tokens
from .signals import broker_ready


def should_log(level: int) -> bool:
    """
    Return whether this module logs, which it does while the ``RECEIVER_LOGGING`` waffle switch is active.

    :param level: The log level, which is ignored.
    :returns: True if the switch is active.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.RECEIVER_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


@receiver(post_save, sender=SmarterAuthToken)
def handle_auth_token_save(sender, instance, created, **kwargs):
    """
    Invalidate the user's cached API keys, and log the saved SmarterAuthToken: a new key at INFO, an edit at DEBUG.

    A key is named by its public ``key_id`` and its user by id: the token's string form holds the username.

    :param sender: The SmarterAuthToken model.
    :param instance: The saved token.
    :param created: True if the token was created.
    :param kwargs: The rest of the signal's arguments.
    """
    # the user's cached API keys, by the key's name, and by its old name after a rename.
    old_name = getattr(instance, "_loaded_name", None)
    invalidate_cached_auth_tokens(instance.user_id, names=(instance.name, old_name))
    if created:
        logger.info("created API key %s for user_id=%s", instance.key_id, instance.user_id)
        return
    logger.debug("saved API key %s of user_id=%s", instance.key_id, instance.user_id)


@receiver(post_delete, sender=SmarterAuthToken)
def handle_smarter_auth_token_delete(sender, instance, **kwargs):
    """
    Invalidate the user's cached API keys, detach the key's budgets, and log the deleted SmarterAuthToken at INFO.

    :param sender: The SmarterAuthToken model.
    :param instance: The deleted token.
    :param kwargs: The rest of the signal's arguments.
    """
    invalidate_cached_auth_tokens(instance.user_id, names=(instance.name,))
    # pylint: disable=C0415
    from smarter.apps.core.account.models import ResourceConstraint

    ResourceConstraint.objects.filter(resource_locator=instance.record_locator).delete()
    logger.info("deleted API key %s of user_id=%s", instance.key_id, instance.user_id)


@receiver(broker_ready, dispatch_uid=f"{__name__}.broker_ready")
def log_broker_ready(sender, broker, **kwargs):
    """
    Log that a SmarterAuthToken broker is ready, at DEBUG: it is sent for every manifest applied.

    :param sender: The broker's class.
    :param broker: The broker.
    """
    logger.debug("%s is ready", sender.__name__)


# the list view's cached pages are stale when the resources that it shows change. See smarter.apps.core.account.api.web.listview.
connect_listview_cache(
    "SmarterAuthToken", "drf.SmarterAuthToken", "drf.SmarterAuthTokenTag", "llmclient.LLMClientAPIKey"
)
