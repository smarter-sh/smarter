"""
Celery tasks for Extensions.

Each is queued by a function of :mod:`smarter.apps.backoffice.llmtool.tasks.queue`, never with ``.delay()`` or ``.apply_async()``
(ADR-030, rule 10), or sent by Celery Beat.
"""

from smarter.apps.backoffice.llmtool.const import TASK_NAME_PREFIX
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.PLUGIN_LOGGING]
)


@app.task(
    name=f"{TASK_NAME_PREFIX}.check_extension_updates", queue=smarter_settings.app_llmclient_tasks_celery_task_queue
)
def check_extension_updates() -> list[str]:
    """
    Record the newest compatible version of every extension installed from the registry.

    Run daily by Celery beat, so that the admin console can say when an update is available.
    Does nothing while the registry is disabled.

    :returns: The slugs of the extensions for which an update is available.
    :rtype: list[str]
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.llmtool.extension.exceptions import (
        SmarterExtensionRegistryError,
    )
    from smarter.apps.backoffice.llmtool.extension.registry import (
        check_for_updates,
        is_enabled,
    )

    if not is_enabled():
        logger.info("the extension registry is disabled")
        return []
    try:
        return [extension.slug for extension in check_for_updates(refresh=True)]
    except SmarterExtensionRegistryError as e:
        logger.warning("could not check for updates: %s", e)
        return []


__all__ = ["check_extension_updates"]
