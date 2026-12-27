"""
The generations of the web console's cached list pages.

Each list api caches its pages (see :mod:`smarter.apps.core.account.api.web.listview`), and every page's cache
key includes three *generations*, each a value from :func:`listview_cache_generation` that changes when
it is invalidated: the list's, the user's generation of the list, and :data:`LISTVIEW_CACHE_ALL`, the
generation of every list. A new generation leaves the previous pages unread, until they expire. So
invalidating a list is a single cache delete, however many users and pages it has.

These functions need only Django's signals and the cache, so every app can connect its models to the
lists that show them, including the apps below the account app, e.g. the annotations.
"""

import time
from collections.abc import Callable
from typing import Optional

from cache_results import cache_results
from django.apps import apps
from django.db import transaction
from django.db.models.signals import m2m_changed, post_delete, post_save

from smarter.common.conf import smarter_settings
from smarter.lib import logging

from .waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.CACHE_LOGGING])

LISTVIEW_CACHE_ALL = "*"
"""The generation of every list: invalidating it makes the cached pages of every list stale."""


@cache_results(timeout=smarter_settings.subsystem_cache_listview_expiration)
def listview_cache_generation(kind: str, user_profile_id: Optional[int] = None) -> int:  # pylint: disable=W0613
    """
    Return the current generation of a list's cached pages.

    The generation is any value that changes when it is invalidated: the time of the first call
    after the last invalidation, in nanoseconds. It is part of the cache key of every cached page,
    so invalidating it makes all of them stale at once.

    :param kind: The list, e.g. ``LLMClient``, or :data:`LISTVIEW_CACHE_ALL` for every list.
    :param user_profile_id: The user profile whose pages of the list it is, or None for every user's.
    :returns: The generation.
    """
    return time.time_ns()


def invalidate_listview_cache(kind: str, user_profile_id: Optional[int] = None) -> None:
    """
    Make the cached pages of a list stale, once the current transaction commits.

    Waiting for the commit keeps a request that reads the database before the change commits
    from caching the old rows under the new generation. Outside a transaction, it happens at once.

    :param kind: The list, e.g. ``LLMClient``, or :data:`LISTVIEW_CACHE_ALL` for every list.
    :param user_profile_id: The user profile whose pages to make stale, or None for every user's.
    """
    logger.debug("kind=%s user_profile_id=%s", kind, user_profile_id)
    transaction.on_commit(lambda: listview_cache_generation.invalidate(kind, user_profile_id))


def _listview_cache_receiver(kind: str) -> Callable[..., None]:
    """Return a signal receiver that invalidates a list's cached pages."""

    def receiver(sender, **kwargs) -> None:  # pylint: disable=W0613
        # m2m_changed sends pre_ and post_ actions; a change is complete only after the post_ ones.
        action = kwargs.get("action")
        if action is not None and not str(action).startswith("post_"):
            return
        invalidate_listview_cache(kind)

    return receiver


def connect_listview_cache(kind: str, *model_labels: str) -> None:
    """
    Invalidate a list's cached pages whenever one of these models is saved or deleted.

    Call it from an app's ``receivers.py``, which its ``AppConfig.ready()`` imports, so that every
    process connects it, including the Celery workers, which save resources too. List every
    model whose rows the list's serializer shows: the resource, and the related models that it
    nests, e.g. an LLMClient's plugins. A many-to-many model is invalidated by ``m2m_changed``
    too, since ``add()`` and ``remove()`` save no row through ``save()``.

    Several apps may connect models to the same list. An app connects only its own models and those of the apps that it
    is built on, so an app whose resources appear in the list of a lower app calls this function itself.

    Each model's proxy models and multi-table children are connected too, since they send their
    signals as themselves. A change made with ``QuerySet.update()`` sends no signal. Call :func:`invalidate_listview_cache`
    after it, if the list shows what it changes.

    :param kind: The list, e.g. ``LLMClient``, or :data:`LISTVIEW_CACHE_ALL` for every list.
    :param model_labels: The models, as ``app_label.ModelName``, e.g. ``llmclient.LLMClientPlugin``.
    """
    receiver = _listview_cache_receiver(kind)
    for label in model_labels:
        model = apps.get_model(label)
        # a proxy model, e.g. PluginMetaStatic, or a multi-table child, e.g. ApiConnection, sends its
        # signals as itself, not as the model that it extends.
        senders = [candidate for candidate in apps.get_models() if issubclass(candidate, model)]
        for sender in senders:
            dispatch_uid = f"{__name__}.{kind}.{sender._meta.label}"  # pylint: disable=W0212
            post_save.connect(receiver, sender=sender, weak=False, dispatch_uid=f"{dispatch_uid}.post_save")
            post_delete.connect(receiver, sender=sender, weak=False, dispatch_uid=f"{dispatch_uid}.post_delete")
            m2m_changed.connect(receiver, sender=sender, weak=False, dispatch_uid=f"{dispatch_uid}.m2m_changed")
