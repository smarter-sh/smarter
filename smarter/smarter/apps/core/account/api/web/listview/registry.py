"""
Find every resource list of the web console: its api, and the URL of its page.

The search on the console's dashboard and the user data export both go through all of the lists.
:func:`listview_registry` finds the lists in Django's URL patterns, so that a new list is included as soon as it has
URLs, and needn't be registered anywhere.

A list's page is found by the name of its class. For example, the page of ``GuardrailListApiView`` is
``GuardrailListView``. A list whose classes don't follow that rule is logged with a warning, and left out.
"""

import functools
from typing import Iterator, NamedTuple, Sequence, Union

from django.urls import NoReverseMatch, URLPattern, URLResolver, get_resolver
from django.urls import reverse as django_reverse

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .views import SmarterListApiView

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.CACHE_LOGGING])


LISTVIEW_PAGE_SUFFIX = "ListView"
"""The suffix of the class names of the lists' pages, e.g. ``GuardrailListView``."""


class ListviewEntry(NamedTuple):
    """
    One resource list of the web console, such as the Guardrails: the api that returns its rows, and its page's URL.

    :func:`listview_registry` creates one for each list that it finds. The search on the console's dashboard and the
    user data export use :attr:`view_class` to read the resources that a user may see. :attr:`label` is the list's
    name for the user, and :attr:`page_url` is where a link to the list leads.
    """

    view_class: type["SmarterListApiView"]
    """The class of the list's api, e.g. ``GuardrailListApiView``."""

    page_url: str
    """The path of the list's page in the web console, e.g. ``/guardrail/``."""

    @property
    def label(self) -> str:
        """
        Return the list's name, for the user.

        :returns: The api's :attr:`~SmarterListApiView.listview_label` or, without one, its model's plural verbose
            name.
        """
        if self.view_class.listview_label:
            return self.view_class.listview_label
        model = self.view_class.model
        return str(model._meta.verbose_name_plural)  # pylint: disable=W0212


def _is_page_view(view_class: type) -> bool:
    """
    Return whether a view class is the page of a list, judging by its name.

    :param view_class: The view class.
    :returns: True if the name ends with :data:`LISTVIEW_PAGE_SUFFIX`, and the class isn't a list's api.
    """
    if not view_class.__name__.endswith(LISTVIEW_PAGE_SUFFIX):
        return False
    if issubclass(view_class, SmarterListApiView):
        return False
    return True


def _walk_pages(
    patterns: Sequence[Union[URLPattern, URLResolver]], namespaces: tuple[str, ...] = ()
) -> Iterator[tuple[str, str, int]]:
    """
    Find the pages of lists in some URL patterns, at any depth.

    :param patterns: The URL patterns of a URL configuration.
    :param namespaces: The namespaces under which the URL configuration is included.
    :returns: An iterator of ``(class name, URL name, depth)``. The URL name includes its namespaces, e.g.
        ``guardrail:guardrail_list_view``, and the depth is the number of namespaces.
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
    Find the apis of lists in some URL patterns, at any depth.

    :param patterns: The URL patterns of a URL configuration.
    :returns: An iterator of the apis' classes, in the order of the patterns. A class can occur more than once.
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
    Return every resource list of the web console, once each.

    A list is an api class (a :class:`SmarterListApiView`), with URLs under ``/api/web/<app>/listview/``, and the page
    whose class has the same name with ``ListView`` instead of ``ListApiView``. A page can have several URLs. The
    plugins' page, for example, is both under ``/llm-tools/`` and under the dashboard. The entry then has the URL with
    the fewest namespaces, which the console's sidebar links to as well.

    The result is computed once per process, because the URL patterns don't change while it runs.

    :returns: The lists, in the order of the URL patterns. One without a page is left out, and a warning is logged.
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
