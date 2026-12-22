# pylint: disable=unused-argument,too-many-locals
"""
Celery tasks that record what plugins do.

Each is queued by a function of :mod:`smarter.apps.backoffice.llmtool.tasks.queue`, never with ``.delay()`` or ``.apply_async()``
(ADR-030, rule 10), or sent by Celery Beat.
"""

from typing import Optional

from cache_results import cache_results

from smarter.apps.backoffice.llmtool.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.llmtool.manifest.controller import PluginController
from smarter.apps.backoffice.llmtool.models import PluginMeta, PluginSelectorHistory
from smarter.apps.backoffice.llmtool.plugin.base import SmarterPluginError
from smarter.apps.backoffice.prompt.const import SMARTER_CHAT_SESSION_KEY_NAME
from smarter.apps.core.account.caching import get_cached_user_for_user_id
from smarter.apps.core.account.models import User, UserProfile
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType, required
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.PLUGIN_LOGGING]
)


def selecting_user_profile(user_profile_id: Optional[int], user_id: Optional[int]) -> Optional[UserProfile]:
    """
    Return the profile of the user whose prompt selected a plugin, for :func:`create_plugin_selector_history`.

    :param user_profile_id: The profile's id, if the caller knows it.
    :param user_id: The user's id, used when there is no profile id.
    :returns: The profile, or None if the user was deleted after the task was queued, which a retry can't fix.
    :raises SmarterPluginError: If neither id resolves to a profile.
    """
    user_profile = UserProfile.get_cached_object(pk=user_profile_id) if user_profile_id else None
    if user_id and not user_profile:
        try:
            user = get_cached_user_for_user_id(user_id=user_id)
        except User.DoesNotExist:
            logger.warning(
                "user_id: %s no longer exists. Plugin selector history is not recorded.",
                user_id,
            )
            return None
        user_profile = UserProfile.get_cached_object(user=user) if user else None
    if not user_profile:
        raise SmarterPluginError(
            f"UserProfile could not be resolved for user_id: {user_id}, user_profile_id: {user_profile_id}"
        )
    return user_profile


@app.task(
    name=f"{TASK_NAME_PREFIX}.create_plugin_selector_history",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def create_plugin_selector_history(*args, **kwargs):
    """
    Create plugin selector history.

    This Celery task records a user's plugin selection event, including search terms, input text, messages,
    and session key. It is typically called when a user interacts with the plugin selector UI.

    :param args: Positional arguments (unused).
    :type args: tuple
    :param kwargs: Keyword arguments containing context for the selector history.
    :type kwargs: dict

    **Expected kwargs:**
        - user_id (int): The ID of the user performing the selection.
        - plugin_id (int): The ID of the selected plugin.
        - input_text (str, optional): The user's input text.
        - messages (list[dict], optional): List of message objects.
        - search_term (str, optional): The search term used by the user.
        - session_key (str, optional): The prompt session key.

    :return: None

    .. important::

        - invoked by the ``plugin_selected`` signal.
        - This task will not create a history record if the plugin or user profile cannot be resolved.
        - If the plugin controller cannot be instantiated, an error is logged and no history is created.

    .. seealso::

        - :class:`PluginSelectorHistory`
        - :class:`PluginController`
        - :class:`SmarterPluginError`

    **Example usage**:

    .. code-block:: python

        from smarter.apps.backoffice.llmtool.tasks.queue import queue_create_plugin_selector_history

        queue_create_plugin_selector_history(
            plugin_id=7,
            user_id=42,
            input_text="Show me weather plugins",
            messages=None,
            search_term="weather",
        )
    """

    @cache_results()
    def cached_plugin_by_id(plugin_id: int) -> Optional[PluginMeta]:
        """Retrieve PluginMeta by ID with caching."""
        try:
            return PluginMeta.objects.get(id=plugin_id)
        except PluginMeta.DoesNotExist:
            return None

    user_profile = selecting_user_profile(kwargs.get("user_profile_id"), kwargs.get("user_id"))
    if user_profile is None:
        return
    plugin_id = kwargs.get("plugin_id")
    plugin_meta = cached_plugin_by_id(plugin_id) if plugin_id else None
    if plugin_meta is None:
        logger.error(
            "plugin_id: %s, user_profile: %s, error: plugin not found",
            plugin_id,
            user_profile,
        )
        return
    try:
        # to catch a race situation in unit tests.
        plugin_controller = PluginController(
            user_profile=user_profile,
            plugin_meta=plugin_meta,
        )
        if not plugin_controller or not plugin_controller.plugin:
            raise SmarterPluginError(
                f"PluginController could not be created for plugin_id: {plugin_id}, user_profile: {user_profile}"
            )
        plugin = plugin_controller.plugin
    except SmarterPluginError as e:
        logger.error(
            "plugin_id: %s, user_profile: %s, error: %s",
            plugin_id,
            user_profile,
            e,
        )
        return

    logger.info(
        "plugin_id: %s, user_profile: %s",
        plugin.id,
        user_profile,
    )
    input_text: Optional[str] = kwargs.get("input_text")
    messages: Optional[list[SmarterDictType]] = kwargs.get("messages")
    search_term: Optional[str] = kwargs.get("search_term")
    session_key: Optional[str] = kwargs.get(SMARTER_CHAT_SESSION_KEY_NAME)

    PluginSelectorHistory.objects.create(
        plugin_selector=required(plugin.plugin_selector, "plugin_selector"),
        search_term=search_term,
        messages={"input_text": input_text} if input_text else messages,
        session_key=session_key,
    )


@app.task(
    name=f"{TASK_NAME_PREFIX}.create_plugin_charge",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def create_plugin_charge(*args, **kwargs):
    """
    Record a charge for a plugin call.

    Not implemented: it does nothing.

    :param args: Ignored.
    :param kwargs: Ignored.
    """


__all__ = ["create_plugin_charge", "create_plugin_selector_history"]
