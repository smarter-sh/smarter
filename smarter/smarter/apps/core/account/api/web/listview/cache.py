"""
Cache the pages of the web console's resource lists, per user.

:func:`cached_listview_page` returns a page from Redis, or builds it with the list's own
:meth:`~smarter.apps.core.account.api.web.listview.views.SmarterListApiView.build_page` and stores it. Every value
that can change the page is one of its parameters, and so part of the cache key. The package's docstring,
:mod:`smarter.apps.core.account.api.web.listview`, explains how a page becomes stale.

A cached page can't depend on the HTTP request for which it happened to be built, because later requests receive it
too. The serializers need a request, though, so :class:`ListviewPageRequest` takes its place.
"""

from typing import TYPE_CHECKING, Optional
from urllib.parse import urlparse

from cache_results import cache_results
from django.contrib.auth.models import User
from django.http import HttpRequest
from django.utils.module_loading import import_string

from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

if TYPE_CHECKING:
    from .views import SmarterListApiView

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.CACHE_LOGGING])


class ListviewPageRequest(HttpRequest):
    """
    Stand in for the HTTP request when a list page is serialized for the cache.

    A cached page is returned to every later request of the same user, so nothing in it may come from the request that
    caused it to be built. A serializer still reads two things from its request, and this one provides them:

    - **The user**, on whom fields such as ``can_delete`` depend.
    - **The host and scheme**, from which ``build_absolute_uri()`` makes the URL of a file, such as a Provider's
      ``logo``. They are always those of the platform, :attr:`smarter_settings.environment_url`, whatever host name
      the browser used.

    :meth:`~smarter.apps.core.account.api.web.listview.views.SmarterListApiView.build_page` creates one for each page
    that it builds.

    :param user: The user whose page it is.
    """

    def __init__(self, user: User):
        super().__init__()
        url = urlparse(smarter_settings.environment_url)
        self.user = user
        self.META["HTTP_HOST"] = url.netloc
        self._listview_scheme = url.scheme or "https"

    def _get_scheme(self) -> str:
        """
        Return the platform's scheme, instead of the ``http`` that Django's request returns by default.

        :returns: ``https``, or ``http`` if the platform's URL has that.
        """
        return self._listview_scheme


@cache_results(timeout=smarter_settings.subsystem_cache_listview_expiration)
def cached_listview_page(  # pylint: disable=W0613,R0913,R0917
    view: str,
    kind_generation: int,
    user_generation: int,
    all_generation: int,
    user_profile_id: int,
    ownership_filter: str,
    page: Optional[str],
    page_size: Optional[str],
    search: str,
    ordering: str,
    list_filter: str,
    tags: tuple[str, ...] = (),
    annotations: tuple[str, ...] = (),
) -> SmarterDictType:
    """
    Return one page of a list, from the cache if it is there.

    The parameters are the cache key. The function doesn't read the three generations. They are parameters only so
    that a new generation makes the earlier pages stale: see
    :func:`~smarter.lib.django.listview_cache.listview_cache_generation`.

    :param view: The dotted path of the list's class, whose
        :meth:`~smarter.apps.core.account.api.web.listview.views.SmarterListApiView.build_page` builds the page.
    :param kind_generation: The list's generation.
    :param user_generation: The user's generation of the list.
    :param all_generation: The generation of every list.
    :param user_profile_id: The id of the user profile whose page it is.
    :param ownership_filter: ``owned``, ``shared`` or ``all``.
    :param page: The ``page`` query parameter, as received.
    :param page_size: The ``page_size`` query parameter, as received.
    :param search: The ``search`` query parameter.
    :param ordering: The ``ordering`` query parameter.
    :param list_filter: The ``filter`` query parameter.
    :param tags: The ``tag`` query parameters, cleaned with
        :func:`~smarter.apps.core.platform.pagination.clean_query_values`.
    :param annotations: The ``annotation`` query parameters, cleaned the same way.
    :returns: The response of the list's api, as JSON-compatible values.
    """
    # pylint: disable=C0415
    from smarter.apps.core.account.models import UserProfile

    view_class: type["SmarterListApiView"] = import_string(view)
    user_profile = UserProfile.objects.select_related("user", "account").get(id=user_profile_id)
    logger.debug(
        "building %s page=%s for user_profile %s",
        view,
        page,
        user_profile_id,
    )
    return view_class.build_page(
        user_profile,
        ownership_filter,
        page=page,
        page_size=page_size,
        search=search,
        ordering=ordering,
        list_filter=list_filter,
        tags=tags,
        annotations=annotations,
    )
