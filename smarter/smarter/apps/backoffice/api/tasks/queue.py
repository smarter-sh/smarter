"""
The one place that queues the API app's Celery tasks.

Every task of the app is queued by a function of this module, never by ``<task>.delay()`` or
``<task>.apply_async()`` anywhere else (ADR-030, rule 10, issue #1098). Celery Beat sends the scheduled ones by their
names.
"""

from django.db import transaction
from django.utils.translation import gettext as _

from smarter.apps.backoffice.api.models import RepositoryApply
from smarter.apps.backoffice.api.repositories.apply import (
    REPOSITORY_APPLIES_PER_DAY,
    RepositoryApplyRefusedError,
    normalize_repository_url,
    runs_started_today,
)
from smarter.apps.core.account.models import UserProfile
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .repositories import apply_repository

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])


def queue_apply_repository(user_profile: UserProfile, url: str) -> tuple[RepositoryApply, bool]:
    """
    Start a batch apply of a repository, unless one of the user's is in progress, and queue :func:`~smarter.apps.backoffice.api.tasks.repositories.apply_repository`.

    The web console's Apply page calls it. The task is queued once the run's row is committed, so that the worker
    finds it.

    :param user_profile: The user, as whom the manifests are applied.
    :param url: The repository's url.
    :returns: The run, and True if it was started now, or False if one was already in progress.
    :raises RepositoryApplyRefusedError: If the url isn't a public GitHub repository's, or the user started
        :data:`~smarter.apps.backoffice.api.repositories.apply.REPOSITORY_APPLIES_PER_DAY` runs in the last 24 hours.
    """
    normalized = normalize_repository_url(url)
    latest = RepositoryApply.objects.filter(user_profile=user_profile).order_by("-created_at", "-pk").first()
    if latest is not None and latest.is_in_progress:
        logger.info("batch apply %s is in progress.", latest.pk)
        return latest, False
    if runs_started_today(user_profile) >= REPOSITORY_APPLIES_PER_DAY:
        message = _("You can apply %(count)s repositories a day. Please try again tomorrow.") % {
            "count": REPOSITORY_APPLIES_PER_DAY
        }
        raise RepositoryApplyRefusedError(message)
    run = RepositoryApply.objects.create(user_profile=user_profile, url=normalized)
    run_id = run.pk
    transaction.on_commit(lambda: apply_repository.delay(run_id))
    logger.info("started batch apply %s of %s.", run_id, normalized)
    return run, True


__all__ = ["queue_apply_repository"]
