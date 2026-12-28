"""
Django signal receivers of the prompt app.

One deletes a media file from the platform's storage after its row is deleted. The others log: a chat's session and
configuration, the deletion of plugins, and the rows of the prompt history. A session key is a credential, and a
conversation is private, so neither belongs in a message of these receivers.
"""

# pylint: disable=W0612,W0613,C0115
from typing import Optional

from django.core.handlers.asgi import ASGIRequest
from django.db.models.signals import post_delete, post_save, pre_delete
from django.dispatch import receiver

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.llmtool.signals import plugin_deleting
from smarter.apps.core.account.mixins.request import SmarterRequestType
from smarter.common.utils import mask_url_query
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.signals import get_sender_name
from smarter.lib.typing import SmarterDictType

from .models import Prompt, PromptMedia, PromptPluginUsage, PromptToolCall
from .signals import (
    platform_turn_changed,
    prompt_config_invoked,
    prompt_session_invoked,
)
from .views.detailviews import PromptConfigView, SmarterPromptSession


def should_log(level):
    """
    Return whether the receivers' DEBUG and INFO messages are logged.

    :param level: The message's level, which is ignored.
    :returns: True if the ``RECEIVER_LOGGING`` waffle switch is on.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.RECEIVER_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)
logger_level = logger.getEffectiveLevel()
prefix = __name__
"""The start of the receivers' dispatch ids."""


@receiver(post_delete, sender=PromptMedia, dispatch_uid=prefix + ".prompt_media_deleted")
def handle_prompt_media_deleted(sender, instance: PromptMedia, **kwargs):
    """
    Queue the deletion of a media file from the platform's storage, once its row is deleted.

    The row is deleted with its chat session, e.g. by the history's purge or a visitor's request to be forgotten.

    :param sender: :class:`~smarter.apps.backoffice.prompt.models.PromptMedia`.
    :param instance: The deleted row.
    :param kwargs: Other signal arguments, unused.
    """
    # imported here, because the queue imports the tasks, which import the models that import this module's app.
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.llmtool.attachments.view import stored_data_url

    from .tasks.queue import queue_delete_prompt_media_object

    if not instance.object_key:
        # an attached file that could not be read has no object.
        return
    if instance.is_attachment and instance.kind == PromptMedia.Kinds.IMAGE:
        # the copy in Redis, which the LLM's requests are sent.
        stored_data_url.invalidate(instance.pk)
    queue_delete_prompt_media_object(instance.object_key)


@receiver(plugin_deleting, dispatch_uid=prefix + ".plugin_deleting")
def handle_plugin_deleting(sender, plugin, plugin_meta: PluginMeta, **kwargs):
    """
    Log that a plugin is being deleted.

    :param sender: The object that sent the signal.
    :param plugin: The plugin being deleted.
    :param plugin_meta: The plugin's PluginMeta.
    :param kwargs: Other signal arguments, unused.
    """
    logger.info(
        "by %s %s is being deleted. Pruning its usage records.",
        get_sender_name(sender),
        plugin_meta.name,
    )


# prompt_session_invoked.send(sender=self.__class__, instance=self, request=request)
@receiver(prompt_session_invoked, dispatch_uid="prompt_session_invoked")
def handle_chat_session_invoked(
    sender, instance: SmarterPromptSession, request: Optional[ASGIRequest], *args, **kwargs
):
    """
    Log, at DEBUG, that a prompt session was invoked, with the request's url.

    :param sender: The object that sent the signal.
    :param instance: The prompt session.
    :param request: The request that invoked it.
    :param args: Unused positional arguments.
    :param kwargs: Other signal arguments, unused.
    """
    if isinstance(request, ASGIRequest):
        url: str = mask_url_query(request.build_absolute_uri())
    else:
        url = "missing request object"

    # the session's text has its session key, which the log's SmarterFormatter masks.
    logger.debug(
        "by %s %s - %s",
        get_sender_name(sender),
        instance,
        url,
    )


@receiver(prompt_config_invoked, dispatch_uid="prompt_config_invoked")
def handle_chat_config_invoked(
    sender, instance: PromptConfigView, request: SmarterRequestType, data: SmarterDictType, *args, **kwargs
):
    """
    Log that a chat's configuration was requested: its url at INFO, and the names of its fields at DEBUG.

    The values are not logged, because the configuration has the history of the chat, which is what people wrote.

    The url is logged with :func:`~smarter.common.utils.mask_url_query`, because clients send the chat's session key in
    its query string, and the key is a credential for the chat.

    :param sender: The class of the view that sent the signal.
    :param instance: The view.
    :param request: The request.
    :param data: The configuration.
    :param args: Unused positional arguments.
    :param kwargs: Other signal arguments, unused.
    """
    url: Optional[str] = instance.url
    masked_url = mask_url_query(url)

    logger.info("%s", masked_url)
    configuration = data.get("data", {})
    logger.debug("configuration fields: %s", list(configuration))


# pylint: disable=W0612


# ------------------------------------------------------------------------------
# prompt provider receivers.
# ------------------------------------------------------------------------------


# ------------------------------------------------------------------------------
# Custom function receivers.
# ------------------------------------------------------------------------------


# ------------------------------------------------------------------------------
# Django model receivers.
# ------------------------------------------------------------------------------
@receiver(post_save, sender=Prompt)
def handle_chat_post_save(sender, instance, created, **kwargs):
    """
    Log, at DEBUG, that a Prompt was created or updated.

    :param sender: The Prompt model class.
    :param instance: The saved Prompt.
    :param created: True if the row was created, False if updated.
    :param kwargs: Other signal arguments, unused.
    """
    if created:
        logger.debug("Prompt record created.")
    else:
        logger.debug("Prompt record updated.")


@receiver(post_save, sender=PromptToolCall)
def handle_chat_tool_call_post_save(sender, instance, created, **kwargs):
    """
    Log, at DEBUG, that a PromptToolCall was created or updated.

    :param sender: The PromptToolCall model class.
    :param instance: The saved PromptToolCall.
    :param created: True if the row was created, False if updated.
    :param kwargs: Other signal arguments, unused.
    """
    if created:
        logger.debug("PromptToolCall record created.")
    else:
        logger.debug("PromptToolCall record updated.")


@receiver(post_save, sender=PromptPluginUsage)
def handle_chat_plugin_usage_post_save(sender, instance, created, **kwargs):
    """
    Log, at DEBUG, that a PromptPluginUsage was created or updated.

    :param sender: The PromptPluginUsage model class.
    :param instance: The saved PromptPluginUsage.
    :param created: True if the row was created, False if updated.
    :param kwargs: Other signal arguments, unused.
    """
    if created:
        logger.debug("PromptPluginUsage record created.")
    else:
        logger.debug("PromptPluginUsage record updated.")


@receiver(pre_delete, sender=PromptToolCall)
def handle_chat_tool_call_post_delete(sender, instance, **kwargs):
    """
    Log that a PromptToolCall is being deleted (a ``pre_delete`` receiver).

    :param sender: The PromptToolCall model class.
    :param instance: The PromptToolCall being deleted.
    :param kwargs: Other signal arguments, unused.
    """
    logger.info("PromptToolCall record %s deleting", instance)


@receiver(pre_delete, sender=PromptPluginUsage)
def handle_chat_plugin_usage_post_delete(sender, instance, **kwargs):
    """
    Log that a PromptPluginUsage is being deleted (a ``pre_delete`` receiver).

    :param sender: The PromptPluginUsage model class.
    :param instance: The PromptPluginUsage being deleted.
    :param kwargs: Other signal arguments, unused.
    """
    logger.info("PromptPluginUsage record %s deleting", instance)


@receiver(platform_turn_changed, dispatch_uid="platform_turn_changed")
def handle_platform_turn_changed(sender, session_id: int, is_answering: bool, **kwargs):
    """
    Log, at DEBUG, that a prompt of the platform's started or ended in a chat session.

    :param sender: What sent the signal.
    :param session_id: The id of the session's Prompt.
    :param is_answering: Whether it started.
    :param kwargs: Other signal arguments, unused.
    """
    logger.debug("prompt %s: the platform's own prompt %s", session_id, "started" if is_answering else "ended")
