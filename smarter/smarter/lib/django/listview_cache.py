"""
Invalidation of the cached pages of the web console's lists.

Each list API caches its pages (:mod:`smarter.apps.core.account.api.web.listview`). The cache key of a page includes
three *generations*, which are values returned by :func:`listview_cache_generation`: that of the list, that of the list
for the current user, and that of all lists (:data:`LISTVIEW_CACHE_ALL`). Invalidating a generation changes its value,
so the existing pages are no longer found, and eventually expire. A list is therefore invalidated by deleting a single
cache entry, regardless of the number of users and pages.

This module depends only on Django's signals and the cache, so that any app can connect its models to the lists that
display them, including the apps in the layers below the account app.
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
"""The kind that represents all lists.

Invalidating its generation invalidates the cached pages of every list.
"""


@cache_results(timeout=smarter_settings.subsystem_cache_listview_expiration)
def listview_cache_generation(kind: str, user_profile_id: Optional[int] = None) -> int:  # pylint: disable=W0613
    """
    Return the current generation of the cached pages of a list.

    The generation is the time of the first call after the last invalidation, in nanoseconds. It is part of the cache
    key of every page, so the pages become stale when it is invalidated.

    :param kind: The kind of the list, e.g. ``LLMClient``, or :data:`LISTVIEW_CACHE_ALL` for all lists.
    :param user_profile_id: The id of the user profile whose pages are concerned, or None for all users.
    :returns: The generation.
    """
    return time.time_ns()


def invalidate_listview_cache(kind: str, user_profile_id: Optional[int] = None) -> None:
    """
    Invalidate the cached pages of a list when the current transaction is committed.

    If they were invalidated earlier, a concurrent request could cache the old rows under the new generation. Outside a
    transaction, the pages are invalidated immediately.

    :param kind: The kind of the list, e.g. ``LLMClient``, or :data:`LISTVIEW_CACHE_ALL` for all lists.
    :param user_profile_id: The id of the user profile whose pages are invalidated, or None for all users.
    """
    logger.debug("kind=%s user_profile_id=%s", kind, user_profile_id)
    transaction.on_commit(lambda: listview_cache_generation.invalidate(kind, user_profile_id))


def _listview_cache_receiver(kind: str) -> Callable[..., None]:
    """
    Return a signal receiver that invalidates the cached pages of a list.

    The receiver ignores the ``pre_`` actions of ``m2m_changed``, because the change is complete only after the
    ``post_`` actions.

    :param kind: The kind of resource that the list contains.
    :returns: The receiver.
    """

    def receiver(sender, **kwargs) -> None:  # pylint: disable=W0613
        """
        Invalidate the cached pages of the list, after a change.

        :param sender: The model whose signal it is.
        :param kwargs: The signal's arguments, of which ``action`` tells whether a many-to-many change is complete.
        """
        # m2m_changed sends pre_ and post_ actions; a change is complete only after the post_ ones.
        action = kwargs.get("action")
        if action is not None and not str(action).startswith("post_"):
            return
        invalidate_listview_cache(kind)

    return receiver


def connect_listview_cache(kind: str, *model_labels: str) -> None:
    """
    Invalidate the cached pages of a list whenever an instance of one of the given models is saved or deleted.

    Call this function in the ``receivers.py`` module of an app, which ``AppConfig.ready()`` imports, so that the
    signals are connected in every process, including the Celery workers. Specify every model whose data the list
    displays: the resource itself, and the related models that its serializer includes, e.g. the plugins of an
    LLMClient. For many-to-many relations, the ``m2m_changed`` signal is connected as well, since ``add()`` and
    ``remove()`` don't call ``save()``.

    Several apps can connect models to the same list. Each app connects only its own models and those of the apps on
    which it depends. An app whose resources are displayed in a list of a lower app therefore calls this function
    itself.

    The proxy models and multi-table children of each model are also connected, since signals are sent with the subclass
    as the sender. ``QuerySet.update()`` doesn't send signals. If it changes data that the list displays, call
    :func:`invalidate_listview_cache` afterwards.

    :param kind: The kind of the list, e.g. ``LLMClient``, or :data:`LISTVIEW_CACHE_ALL` for all lists.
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
