"""Every list of the web console: its list api, and the url of its console page."""

import functools
from typing import Iterator, NamedTuple, Sequence, Union

from django.urls import NoReverseMatch, URLPattern, URLResolver, get_resolver
from django.urls import reverse as django_reverse

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .views import SmarterListApiView

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.CACHE_LOGGING])


LISTVIEW_PAGE_SUFFIX = "ListView"
"""The suffix of the class name of a list's console page, e.g. GuardrailListView."""


class ListviewEntry(NamedTuple):
    """A list of the web console: its list api, and the url of its console page."""

    view_class: type["SmarterListApiView"]
    """The list api, e.g. GuardrailListApiView."""

    page_url: str
    """The path of the list's console page, e.g. ``/guardrail/``."""

    @property
    def label(self) -> str:
        """The list's name: the list api's :attr:`~SmarterListApiView.listview_label`, or its model's plural verbose name."""
        if self.view_class.listview_label:
            return self.view_class.listview_label
        model = self.view_class.model
        return str(model._meta.verbose_name_plural)  # pylint: disable=W0212


def _is_page_view(view_class: type) -> bool:
    """Whether a view class is a list's console page: a ``...ListView`` that is not a list api."""
    if not view_class.__name__.endswith(LISTVIEW_PAGE_SUFFIX):
        return False
    if issubclass(view_class, SmarterListApiView):
        return False
    return True


def _walk_pages(
    patterns: Sequence[Union[URLPattern, URLResolver]], namespaces: tuple[str, ...] = ()
) -> Iterator[tuple[str, str, int]]:
    """
    Yield each list's console page of ``patterns``: its class's name, its url name, and how deeply it is included.

    :param patterns: The url patterns of a urlconf.
    :param namespaces: The namespaces that the urlconf is included under.
    :returns: An iterator of ``(page class name, page url name, depth)``, where the url name is
        joined with its namespaces, e.g. ``guardrail:guardrail_list_view``, and the depth is the
        number of namespaces.
    """
    for pattern in patterns:
        if isinstance(pattern, URLResolver):
            namespace = (pattern.namespace,) if pattern.namespace else ()
            yield from _walk_pages(pattern.url_patterns, namespaces + namespace)
            continue
        if not pattern.name:
            continue
        view_class = getattr(pattern.callback, "view_class", None)
        if not isinstance(view_class, type):
            continue
        if not _is_page_view(view_class):
            continue
        page_name = ":".join(namespaces + (pattern.name,))
        yield view_class.__name__, page_name, len(namespaces)


def _walk_list_apis(patterns: Sequence[Union[URLPattern, URLResolver]]) -> Iterator[type[SmarterListApiView]]:
    """
    Yield each list api of ``patterns``, at any depth, e.g. those under ``/api/web/``.

    :param patterns: The url patterns of a urlconf.
    :returns: An iterator of list api classes, in the urlconf's order, possibly repeated.
    """
    for pattern in patterns:
        if isinstance(pattern, URLResolver):
            yield from _walk_list_apis(pattern.url_patterns)
            continue
        view_class = getattr(pattern.callback, "view_class", None)
        if not isinstance(view_class, type):
            continue
        if issubclass(view_class, SmarterListApiView):
            yield view_class


@functools.cache
def listview_registry() -> tuple[ListviewEntry, ...]:
    """
    Return every list of the web console, found in the root urlconf, once per list api.

    A list is a list api (a :class:`SmarterListApiView`), which the web console's api routes
    (``/api/web/<app>/listview/``), and its console page, the view whose class is named after the
    api's with ``ListView`` for ``ListApiView``, e.g. GuardrailListView for GuardrailListApiView. A
    page that is included more than once, e.g. the plugins' under ``/llm-tools/`` and under the
    dashboard, gives the url of its shallowest inclusion, which the sidebar links to too. The
    urlconf doesn't change while the process runs, so the registry is computed once per process.

    :returns: The lists, in the urlconf's order.
    """
    url_patterns = get_resolver().url_patterns

    # the url name of each console page, by its class's name, from its shallowest inclusion.
    pages: dict[str, tuple[int, str]] = {}
    for page_class_name, page_name, depth in _walk_pages(url_patterns):
        known = pages.get(page_class_name)
        if known is None or depth < known[0]:
            pages[page_class_name] = (depth, page_name)

    retval: list[ListviewEntry] = []
    seen: set[type[SmarterListApiView]] = set()
    for view_class in _walk_list_apis(url_patterns):
        if view_class in seen:
            continue
        seen.add(view_class)
        page_class_name = view_class.__name__.replace("ListApiView", LISTVIEW_PAGE_SUFFIX)
        page = pages.get(page_class_name)
        if page is None:
            logger.warning(
                "found no page %s for %s",
                page_class_name,
                view_class,
            )
            continue
        page_name = page[1]
        try:
            page_url = django_reverse(page_name)
        except NoReverseMatch:
            logger.warning("can't reverse %s's page %s", view_class, page_name)
            continue
        retval.append(ListviewEntry(view_class=view_class, page_url=page_url))
    return tuple(retval)
