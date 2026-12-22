# pylint: disable=unused-argument
"""
Django signal receivers for secret app.

Their messages name a Secret as ``Secret <name>`` or ``Secret id <id>``, never ``Secret: <name>``: the
platform's log collector redacts any value that follows ``secret:`` (see ``loki.process "redact"`` in
``helm/charts/smarter/values.yaml``), and a Secret's name is what operators need to see.
"""

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.forms.models import model_to_dict

from smarter.apps.core.account.models import UserProfile
from smarter.lib import json, logging
from smarter.lib.django import waffle
from smarter.lib.django.listview import connect_listview_cache
from smarter.lib.django.waffle import SmarterWaffleSwitches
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
    """Check if logging should be done based on the waffle switch."""
    return waffle.switch_is_active(SmarterWaffleSwitches.RECEIVER_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


def sender_name(sender) -> str:
    """
    The name of a signal's sender, which is a class, e.g. ``SecretTransformer``.

    :param sender: The sender.
    :returns: Its name.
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
    Log a deleted Secret.

    :param sender: The model class.
    :param instance: The Secret that was deleted.
    """
    logger.info(
        "Secret %s, id: %s",
        instance,
        instance.id,  # type: ignore
    )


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
    Log the ``secret_deleted`` signal.

    :param sender: The signal's sender.
    :param secret_id: The deleted Secret's id.
    :param secret_name: The deleted Secret's name.
    """
    logger.info(
        "from %s, Secret id %s, name: %s",
        sender_name(sender),
        secret_id,
        secret_name,
    )


@receiver(secret_ready)
def secret_ready_receiver(sender, secret: SecretTransformer, **kwargs):
    """Signal receiver for secret_ready signal.

    DEBUG: it fires on every load of a Secret.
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
    Log the ``secret_accessed`` signal.

    The message names the Secret as ``Secret <name>``, not ``Secret: <name>``: the platform's
    log collector redacts any value that follows ``secret:`` (see ``loki.process "redact"`` in
    ``helm/charts/smarter/values.yaml``), and a Secret's name is what operators need to see.

    :param sender: The signal's sender.
    :param secret: The Secret that was read.
    :param user_profile: The user profile that read it.
    """
    logger.info(
        "Secret %s (id %s) read by user profile %s",
        secret.name,
        secret.id,  # type: ignore
        user_profile.pk,
    )


@receiver(secret_initializing)
def secret_initializing_receiver(sender, secret_name: str, user_profile: UserProfile, **kwargs):
    """Signal receiver for secret_initializing signal.

    DEBUG: it fires on every load of a Secret.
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
    Log the ``secret_saved`` signal, and dump the Secret, without its encrypted value, at DEBUG.

    :param sender: The signal's sender.
    :param secret: The transformer of the Secret that was saved.
    :param user_profile: The user profile that saved it.
    :raises ValueError: when the transformer has no Secret.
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
    Log the ``secret_updated`` signal, and dump the Secret, without its encrypted value, at DEBUG.

    :param sender: The signal's sender.
    :param secret: The transformer of the Secret that was updated.
    :param user_profile: The user profile that updated it.
    :raises ValueError: when the transformer has no Secret.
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


# the list view's cached pages are stale when the resources that it shows change. See smarter.lib.django.listview.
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
