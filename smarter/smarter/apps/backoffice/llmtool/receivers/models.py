# pylint: disable=W0613
"""
Logs changes to the llmtool app's rows, and deletes the Secrets of a deleted FileLibraryPlugin's OAuth tokens.

They are receivers of Django's ``post_save`` and ``pre_delete``. A row is logged by its id, not its content, where the
content can hold credentials or what a person wrote.
"""

from django.db.models.signals import post_delete, post_save, pre_delete
from django.dispatch import receiver

from smarter.apps.backoffice.llmtool.models import (
    PluginDataApi,
    PluginDataFileLibrary,
    PluginDataSql,
    PluginDataStatic,
    PluginDataWebsearch,
    PluginMeta,
    PluginPrompt,
    PluginSelector,
    PluginSelectorHistory,
)
from smarter.apps.core.secret.models import Secret
from smarter.common.helpers.console_helpers import SmarterFormattedText
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.RECEIVER_LOGGING])


@receiver(post_save, sender=PluginMeta)
def handle_plugin_meta_saved(sender, instance, created, **kwargs):
    """
    Log, at INFO, that a PluginMeta was created or updated, with its name.

    :param sender: The model class.
    :param instance: The row.
    :param created: True if the row was created, False if it was updated.
    """

    if created:
        logger.info("PluginMeta record created: %s", instance.name)
    else:
        logger.info(
            "PluginMeta record updated: %s",
            instance.name,
        )


@receiver(post_save, sender=PluginSelector)
def handle_plugin_selector_saved(sender, instance, created, **kwargs):
    """
    Log, at INFO, that a PluginSelector was created or updated.

    It logs the row's id and its plugin's id, never its content.

    :param sender: The model class.
    :param instance: The row.
    :param created: True if the row was created, False if it was updated.
    """

    action = "created" if created else "updated"
    logger.info("PluginSelector record %s: id %s, plugin id %s", action, instance.pk, instance.plugin_id)


@receiver(post_save, sender=PluginPrompt)
def handle_plugin_prompt_saved(sender, instance, created, **kwargs):
    """
    Log, at INFO, that a PluginPrompt was created or updated.

    It logs the row's id and its plugin's id, never its content, e.g. its system role.

    :param sender: The model class.
    :param instance: The row.
    :param created: True if the row was created, False if it was updated.
    """

    action = "created" if created else "updated"
    logger.info("PluginPrompt record %s: id %s, plugin id %s", action, instance.pk, instance.plugin_id)


@receiver(post_save, sender=PluginDataStatic)
def handle_plugin_data_saved(sender, instance, created, **kwargs):
    """
    Log, at INFO, that a PluginDataStatic was created or updated.

    It logs the row's id and its plugin's id, never its static data, which may hold personal data such as email
    addresses.

    :param sender: The model class.
    :param instance: The row.
    :param created: True if the row was created, False if it was updated.
    """

    action = "created" if created else "updated"
    logger.info("PluginDataStatic record %s: id %s, plugin id %s", action, instance.pk, instance.plugin_id)


@receiver(post_save, sender=PluginSelectorHistory)
def handle_plugin_selector_history_saved(sender, instance, created, **kwargs):
    """
    Log, at INFO, that a PluginSelectorHistory was created or updated.

    It logs the row's id and its selector's id, never its search term or messages, which are what a user wrote.

    :param sender: The model class.
    :param instance: The row.
    :param created: True if the row was created, False if it was updated.
    """

    action = "created" if created else "updated"
    logger.info(
        "PluginSelectorHistory %s: id %s, plugin selector id %s", action, instance.pk, instance.plugin_selector_id
    )


@receiver(post_save, sender=PluginDataApi)
def handle_plugin_data_api_saved(sender, instance, created, **kwargs):
    """
    Log, at INFO, that a PluginDataApi was created or updated.

    It logs the row's id and its plugin's id, never its content: its headers, url parameters and body may hold
    credentials, e.g. an ``Authorization`` header's value.

    :param sender: The model class.
    :param instance: The row.
    :param created: True if the row was created, False if it was updated.
    """

    action = "created" if created else "updated"
    logger.info("PluginDataApi %s: id %s, plugin id %s", action, instance.pk, instance.plugin_id)


@receiver(post_save, sender=PluginDataSql)
def handle_plugin_data_sql_saved(sender, instance, created, **kwargs):
    """
    Log, at INFO, that a PluginDataSql was created or updated.

    It logs the row's id and its plugin's id, never its content.

    :param sender: The model class.
    :param instance: The row.
    :param created: True if the row was created, False if it was updated.
    """

    action = "created" if created else "updated"
    logger.info("PluginDataSql %s: id %s, plugin id %s", action, instance.pk, instance.plugin_id)


@receiver(pre_delete, sender=PluginDataApi)
def handle_plugin_data_api_pre_delete(sender, instance, **kwargs):
    """
    Log, at INFO, that a PluginDataApi is about to be deleted.

    :param sender: The model class.
    :param instance: The row.
    """
    logger.info(
        "PluginDataApi %s deleting.",
        instance,
    )


@receiver(pre_delete, sender=PluginDataSql)
def handle_plugin_data_sql_pre_delete(sender, instance, **kwargs):
    """
    Log, at INFO, that a PluginDataSql is about to be deleted.

    :param sender: The model class.
    :param instance: The row.
    """
    logger.info(
        "PluginDataSql %s deleting.",
        instance,
    )


@receiver(pre_delete, sender=PluginDataStatic)
def handle_plugin_data_static_pre_delete(sender, instance, **kwargs):
    """
    Log, at INFO, that a PluginDataStatic is about to be deleted.

    :param sender: The model class.
    :param instance: The row.
    """
    logger.info(
        "PluginDataStatic %s deleting.",
        instance,
    )


@receiver(pre_delete, sender=PluginMeta)
def handle_plugin_meta_pre_delete(sender, instance, **kwargs):
    """
    Log, at INFO, that a PluginMeta is about to be deleted.

    :param sender: The model class.
    :param instance: The row.
    """
    logger.info(
        "PluginMeta %s deleting.",
        instance,
    )


@receiver(pre_delete, sender=PluginPrompt)
def handle_plugin_prompt_pre_delete(sender, instance, **kwargs):
    """
    Log, at INFO, that a PluginPrompt is about to be deleted.

    :param sender: The model class.
    :param instance: The row.
    """
    logger.info(
        "PluginPrompt %s deleting.",
        instance,
    )


@receiver(pre_delete, sender=PluginSelector)
def handle_plugin_selector_pre_delete(sender, instance, **kwargs):
    """
    Log, at INFO, that a PluginSelector is about to be deleted.

    :param sender: The model class.
    :param instance: The row.
    """
    logger.info(
        "PluginSelector %s deleting.",
        instance,
    )


@receiver(pre_delete, sender=PluginSelectorHistory)
def handle_plugin_selector_history_pre_delete(sender, instance, **kwargs):
    """
    Log, at INFO, that a PluginSelectorHistory is about to be deleted.

    It logs the row's id, not its ``__str__``, which holds the search term that a user wrote.

    :param sender: The model class.
    :param instance: The row.
    """
    logger.info(
        "PluginSelectorHistory id %s deleting.",
        instance.pk,
    )


@receiver(post_save, sender=PluginDataWebsearch)
def handle_plugin_data_websearch_saved(sender, instance, created, **kwargs):
    """
    Log, at INFO, that a PluginDataWebsearch was created or updated, with its settings.

    :param sender: The model class.
    :param instance: The row.
    :param created: True if the row was created, False if it was updated.
    """
    logger.info(
        "PluginDataWebsearch %s: %s",
        "created" if created else "updated",
        SmarterFormattedText.json(instance.data()),
    )


@receiver(pre_delete, sender=PluginDataWebsearch)
def handle_plugin_data_websearch_pre_delete(sender, instance, **kwargs):
    """
    Log, at INFO, that a PluginDataWebsearch is about to be deleted.

    :param sender: The model class.
    :param instance: The row.
    """
    logger.info(
        "PluginDataWebsearch %s deleting.",
        instance,
    )


@receiver(post_delete, sender=PluginDataFileLibrary)
def file_library_oauth_tokens_deleted(sender, instance: PluginDataFileLibrary, **kwargs):
    """
    Delete the Secrets of a deleted FileLibraryPlugin's OAuth tokens, which Smarter created for it (ADR-040).

    The Secrets that the manifest names, e.g. the OAuth app's client secret, stay: the manifest's author created them,
    and may use them elsewhere.

    :param sender: The model class.
    :param instance: The deleted configuration.
    """
    secret_ids = []
    for secret_id in (instance.oauth_access_token_id, instance.oauth_refresh_token_id):
        if secret_id is not None:
            secret_ids.append(secret_id)
    if not secret_ids:
        return
    Secret.objects.filter(pk__in=secret_ids).delete()
    logger.info("deleted the OAuth token Secrets of FileLibraryPlugin configuration %s", instance.pk)
