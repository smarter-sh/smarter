# pylint: disable=unused-argument
"""
Signal receivers of the API Keys app: what else must happen when an API key changes.

An API key can be changed in many ways: in the web console, with a manifest, by ``manage.py``, or in the Django admin.
Whichever it is, a revoked key must not be listed as active, and a deleted key must not leave its budgets behind. The
receivers are connected to Django's own signals for saving and deleting, so that no code that changes a key has to
remember this.

**What it provides**

- :func:`handle_auth_token_save` discards the owner's cached keys after a key is saved.
- :func:`handle_smarter_auth_token_delete` does the same after a key is deleted, and detaches the key's budgets.
- :func:`log_broker_ready` logs that a manifest broker is ready.
- The call of ``connect_listview_cache()`` makes the cached pages of the console's API key list stale when a key or one
  of its tags changes. The LLMClient app does the same for the keys that an LLMClient requires.

**Rules**

- The log identifies a key by its public ``key_id``, and its owner by id, because the string form of a key contains the
  username. The module logs only while the ``RECEIVER_LOGGING`` waffle switch is active.
- A queryset's ``update()`` sends no signals, so it doesn't run the receivers. Token authentication relies on this when
  it updates ``last_used_at``.
- The signals of token authentication itself are logged by :mod:`smarter.apps.core.platform.receivers`.
"""

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.listview_cache import connect_listview_cache

from .const import API_KEY_LISTVIEW_CACHE_KIND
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
    Discard the owner's cached API keys, and log that a key was saved: a new key at INFO, a change at DEBUG.

    The log identifies the key by its public ``key_id``, and the owner by id, because the string form of a key contains
    the username.

    :param sender: The SmarterAuthToken model.
    :param instance: The key.
    :param created: True if the key is new.
    :param kwargs: Additional signal arguments, which are ignored.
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
    Discard the owner's cached API keys, detach the key's budgets, and log at INFO that the key was deleted.

    :param sender: The SmarterAuthToken model.
    :param instance: The deleted key.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    invalidate_cached_auth_tokens(instance.user_id, names=(instance.name,))
    # pylint: disable=C0415
    from smarter.apps.core.account.models import ResourceConstraint

    ResourceConstraint.objects.filter(resource_locator=instance.record_locator).delete()
    logger.info("deleted API key %s of user_id=%s", instance.key_id, instance.user_id)


@receiver(broker_ready, dispatch_uid=f"{__name__}.broker_ready")
def log_broker_ready(sender, broker, **kwargs):
    """
    Log, at DEBUG, that a SmarterAuthToken broker is ready.

    The level is DEBUG because every manifest that is applied sends the signal.

    :param sender: The broker's class.
    :param broker: The broker.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.debug("%s is ready", sender.__name__)


# the list view's cached pages are stale when the resources that it shows change. See smarter.apps.core.account.api.web.listview.
# The LLMClient app connects its own model of the keys that an LLMClient requires.
connect_listview_cache(API_KEY_LISTVIEW_CACHE_KIND, "drf.SmarterAuthToken", "drf.SmarterAuthTokenTag")
