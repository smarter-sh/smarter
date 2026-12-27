"""
Prevent the serializers of Django REST Framework from querying the database once per row.

A serializer that reads a relation of each object, e.g. the plugins of an LLMClient, causes one query per object in a
list. The list api avoids this by prefetching the relations of the entire page. :func:`related_rows` uses the prefetched
rows, and queries the database only if there are none.
"""

from typing import TypeVar

from django.db import models

_RowT = TypeVar("_RowT", bound=models.Model)


def related_rows(obj: models.Model, accessor: str, row_type: type[_RowT], *select_related: str) -> list[_RowT]:
    """
    Return the related instances of a reverse or many-to-many relation, from the prefetch cache if available.

    A list API prefetches the relations that its serializer needs, with one query per relation for the entire page
    (:class:`smarter.apps.core.account.api.web.listview.views.SmarterListApiView`). If the relation wasn't prefetched,
    e.g. when a single resource is serialized, this function queries it.

    .. code-block:: python

        def get_plugins(self, obj: LLMClient):
            rows = related_rows(obj, "llmclientplugin_set", LLMClientPlugin, "plugin_meta")
            return LLMClientPluginMiniSerializer(rows, many=True).data

    :param obj: The model instance, e.g. an LLMClient.
    :param accessor: The name of the relation's accessor, e.g. ``llmclientplugin_set``.
    :param row_type: The model of the related instances, e.g. ``LLMClientPlugin``.
    :param select_related: The foreign keys to join if the relation is queried.
    :returns: The related instances.
    """
    manager = getattr(obj, accessor)
    prefetched = getattr(obj, "_prefetched_objects_cache", {})
    if accessor in prefetched:
        rows = list(manager.all())
    else:
        queryset = manager.all()
        if select_related:
            queryset = queryset.select_related(*select_related)
        rows = list(queryset)
    return [row for row in rows if isinstance(row, row_type)]
