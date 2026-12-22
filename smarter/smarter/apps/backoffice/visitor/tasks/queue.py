"""
The one place that queues the visitor app's Celery tasks.

Every task of the app is queued by a function of this module, never by ``<task>.delay()`` or
``<task>.apply_async()`` anywhere else (ADR-030, rule 10, issue #1098). So this module is where to look for what
queues a task, and the one place that a test patches so that nothing reaches a real worker. Celery Beat sends
:func:`~smarter.apps.backoffice.visitor.tasks.profiles.purge_visitor_profiles` by its name.
"""

from typing import Optional

from django.db import transaction

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .profiles import count_visitor_profile

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.PROMPT_LOGGING]
)


def queue_count_visitor_profile(visitor_id: Optional[int]) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.visitor.tasks.profiles.count_visitor_profile`, which counts a visitor's profile again.

    The feedback api calls it after each vote of a session that names a visitor. A session without one profiles
    nobody, so nothing is queued. The task is queued once the current transaction commits, so that the worker finds
    the vote.

    :param visitor_id: The id of the visitor whom the vote's chat session names, or None.
    """
    if visitor_id is None:
        logger.debug("the vote's session names no visitor: no profile to count")
        return
    transaction.on_commit(lambda: count_visitor_profile.delay(visitor_id))


__all__ = ["queue_count_visitor_profile"]
