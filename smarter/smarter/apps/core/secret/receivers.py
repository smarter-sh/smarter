# pylint: disable=unused-argument
"""
The audit log of Secrets: who created, changed, read or deleted which Secret.

An operator who investigates a leaked credential needs to know when it was read, and for whom. This module has a
receiver for each signal in :mod:`smarter.apps.core.secret.signals`, except ``broker_ready``, and for Django's
``post_save`` and ``post_delete``. Each receiver writes a log entry.

The module also invalidates the cached pages of the web console's Secret list, whenever a Secret, or a resource that
can refer to one, is saved or deleted. The list shows whether a Secret can be deleted, which depends on those
resources.

**Levels**

Creating, editing, reading and deleting a Secret are logged at INFO. The signals that repeat one of these, or that are
sent each time a Secret is loaded, are logged at DEBUG.

**Rules for the messages**

- No message contains a value or its ciphertext. :func:`secret_log_dict` removes ``encrypted_value``.
- A message names a Secret as ``Secret <name>`` or ``Secret id <id>``, never as ``Secret: <name>``. The platform's log
  collector redacts any value that follows ``secret:`` (see ``loki.process "redact"`` in
  ``helm/charts/smarter/values.yaml``), and operators need to see the name.
"""

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.forms.models import model_to_dict

from smarter.apps.core.account.models import UserProfile
from smarter.lib import json, logging
from smarter.lib.django import waffle
from smarter.lib.django.listview_cache import connect_listview_cache
from smarter.lib.typing import SmarterDictType

from .manifest.transformers.secret import SecretTransformer
from .models import Secret
from .signals import (
    secret_accessed,
    secret_created,
    secret_deleted,
    secret_edited,
    secret_initializing,
    secret_ready,
    secret_saved,
    secret_updated,
)


def should_log(level):
    """
    Return whether this module's logger is enabled, by the waffle switch for receiver logging.

    :param level: The level of the message (unused).
    :returns: True if the switch is active.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.RECEIVER_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


def sender_name(sender) -> str:
    """
    Return the name of a signal's sender, for a log message.

    :param sender: The sender, normally a class.
    :returns: The name of the class, e.g. ``SecretTransformer``, or of the sender's class if the sender is an
        instance.
    """
    return getattr(sender, "__name__", type(sender).__name__)


def secret_log_dict(secret: Secret) -> SmarterDictType:
    """
    Return a Secret's fields for a log message, without its encrypted value.

    The ciphertext is as sensitive as the value: anyone with the logs and the platform's
    encryption key can decrypt it.

    :param secret: The Secret.
    :returns: The Secret's fields, except ``encrypted_value``.
    """
    return model_to_dict(secret, exclude=["encrypted_value"])


@receiver(post_save, sender=Secret)
def secret_post_save(sender: type[Secret], instance: Secret, created, **kwargs):
    """
    Log a saved Secret, without its encrypted value.

    :param sender: The model class.
    :param instance: The Secret that was saved.
    :param created: True if the Secret was created, False if it was updated.
    """
    secret_json = json.dumps(secret_log_dict(instance))
    logger.debug(
        "Secret %s, id: %s created: %s, user_profile: %s",
        secret_json,
        instance.id,  # type: ignore
        created,
        instance.user_profile,
    )


@receiver(post_delete, sender=Secret)
def secret_post_delete(sender: type[Secret], instance: Secret, **kwargs):
    """
    Log a deleted Secret, and send the ``secret_deleted`` signal.

    :param sender: The model class.
    :param instance: The Secret that was deleted.
    """
    logger.info(
        "Secret %s, id: %s",
        instance,
        instance.id,  # type: ignore
    )
    secret_deleted.send(sender=sender, secret_id=instance.pk, secret_name=instance.name)


@receiver(secret_created)
def secret_created_receiver(sender, secret: Secret, **kwargs):
    """
    Log the ``secret_created`` signal.

    :param sender: The signal's sender.
    :param secret: The Secret that was created.
    """
    logger.info(
        "from %s, Secret %s, id: %s, user_profile: %s",
        sender_name(sender),
        secret.name,
        secret.id,  # type: ignore
        secret.user_profile,
    )


@receiver(secret_edited)
def secret_edited_receiver(sender, secret: Secret, **kwargs):
    """
    Log the ``secret_edited`` signal, which the Secret model sends whenever an existing Secret is saved.

    :param sender: The signal's sender.
    :param secret: The Secret that was edited.
    """
    logger.info(
        "from %s, Secret %s, id: %s, user_profile: %s",
        sender_name(sender),
        secret.name,
        secret.id,  # type: ignore
        secret.user_profile,
    )


@receiver(secret_deleted)
def secret_deleted_receiver(sender, secret_id, secret_name, **kwargs):
    """
    Log the ``secret_deleted`` signal, at DEBUG level, because :func:`secret_post_delete` logs the deletion at INFO.

    :param sender: The signal's sender.
    :param secret_id: The deleted Secret's id.
    :param secret_name: The deleted Secret's name.
    """
    logger.debug(
        "from %s, Secret id %s, name: %s",
        sender_name(sender),
        secret_id,
        secret_name,
    )


@receiver(secret_ready)
def secret_ready_receiver(sender, secret: SecretTransformer, **kwargs):
    """
    Log the ``secret_ready`` signal, at DEBUG level, because it is sent each time a Secret is loaded.

    :param sender: The signal's sender.
    :param secret: The transformer of the Secret, which is ready.
    :param kwargs: Other signal arguments (unused).
    """
    logger.debug(
        "from %s, Secret %s, id: %s, user_profile: %s",
        sender_name(sender),
        secret.name,
        secret.id,
        secret.user_profile,
    )


@receiver(secret_accessed)
def secret_accessed_receiver(sender, secret: Secret, user_profile: UserProfile, **kwargs):
    """
    Log that the value of a Secret was read.

    :param sender: The signal's sender.
    :param secret: The Secret whose value was read.
    :param user_profile: The Secret's owner, which is what the model sends. It is not necessarily the user who caused
        the read.
    :param kwargs: Other signal arguments (unused).
    """
    logger.info(
        "Secret %s (id %s) read by user profile %s",
        secret.name,
        secret.id,  # type: ignore
        user_profile.pk,
    )


@receiver(secret_initializing)
def secret_initializing_receiver(sender, secret_name: str, user_profile: UserProfile, **kwargs):
    """
    Log the ``secret_initializing`` signal, at DEBUG level, because it is sent each time a Secret is loaded.

    :param sender: The signal's sender.
    :param secret_name: The name of the Secret that is being loaded, or None if the Secret is identified in another
        way.
    :param user_profile: The user profile that loads it.
    :param kwargs: Other signal arguments (unused).
    """
    logger.debug(
        "from %s name: %s, user_profile: %s",
        sender_name(sender),
        secret_name,
        user_profile,
    )


@receiver(secret_saved)
def secret_saved_receiver(sender, secret: SecretTransformer, user_profile: UserProfile, **kwargs):
    """
    Log the ``secret_saved`` signal, and the Secret's fields without its encrypted value, at DEBUG level.

    :param sender: The signal's sender.
    :param secret: The transformer of the Secret that was saved.
    :param user_profile: The user profile that saved it.
    :param kwargs: Other signal arguments (unused).
    :raises ValueError: If the transformer has no Secret.
    """
    if not secret.secret:
        raise ValueError("secret.secret is None in secret_saved_receiver")

    json_data = json.dumps(secret_log_dict(secret.secret))
    tags = list(secret.secret.tags_list) if secret and hasattr(secret.secret, "tags") else []

    # DEBUG: secret_created or secret_updated already logged this save at INFO.
    logger.debug(
        "from %s, Secret %s, id: %s, user_profile: %s",
        sender_name(sender),
        secret.name,
        secret.id,
        user_profile,
    )
    logger.debug("dump: %s, tags: %s", json_data, tags)


@receiver(secret_updated)
def secret_updated_receiver(sender, secret: SecretTransformer, user_profile: UserProfile, **kwargs):
    """
    Log the ``secret_updated`` signal, and the Secret's fields without its encrypted value, at DEBUG level.

    :param sender: The signal's sender.
    :param secret: The transformer of the Secret that was updated.
    :param user_profile: The user profile that updated it.
    :param kwargs: Other signal arguments (unused).
    :raises ValueError: If the transformer has no Secret.
    """
    if not secret.secret:
        raise ValueError("secret.secret is None in secret_updated_receiver")

    json_data = json.dumps(secret_log_dict(secret.secret))
    tags = list(secret.secret.tags_list) if secret and hasattr(secret.secret, "tags") else []

    # DEBUG: secret_edited already logged this save at INFO.
    logger.debug(
        "from %s, Secret %s, id: %s, user_profile: %s",
        sender_name(sender),
        secret.name,
        secret.id,
        user_profile,
    )
    logger.debug("dump: %s, tags: %s", json_data, tags)


# the list view's cached pages are stale when the resources that it shows change. See smarter.apps.core.account.api.web.listview.
connect_listview_cache(
    "Secret",
    "secret.Secret",
    "connection.ConnectionBase",
    "llmhost.LLMHost",
    "llmtool.PluginDataWebsearch",
    "mcpclient.MCPClient",
    "provider.Provider",
    "proxy.Proxy",
    "vectorsearch.Vectorsearch",
    "vectorstore.VectorstoreMeta",
)
