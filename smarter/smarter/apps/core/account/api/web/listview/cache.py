"""One page of a list api's response, cached per user and per page, and the request that it is built with."""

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
    The request that a cached list page is serialized with, which no http request is.

    A cached page is shared by every request of the user, so it is built without one. Its
    serializer still needs a user, since ``can_delete`` depends on it, and a host and scheme,
    since a file field, e.g. a Provider's ``logo``, is made an absolute url with
    ``request.build_absolute_uri()``. Both are the platform's, :attr:`smarter_settings.environment_url`.

    :param user: The user whose page it is.
    """

    def __init__(self, user: User):
        super().__init__()
        url = urlparse(smarter_settings.environment_url)
        self.user = user
        self.META["HTTP_HOST"] = url.netloc
        self._listview_scheme = url.scheme or "https"

    def _get_scheme(self) -> str:
        """Return the platform's scheme, instead of HttpRequest's ``http``."""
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
    Return one page of a list api's response, from the cache when it holds it.

    Its parameters are the cache key: everything that can change the page. The generations are
    not read, but they make the page stale when the list changes (see :func:`~smarter.lib.django.listview_cache.listview_cache_generation`).

    :param view: The list api's class, as a dotted path, whose :meth:`~smarter.apps.core.account.api.web.listview.views.SmarterListApiView.build_page` builds the page.
    :param kind_generation: The list's generation.
    :param user_generation: The user's generation of the list.
    :param all_generation: The generation of every list.
    :param user_profile_id: The user profile whose page it is.
    :param ownership_filter: ``owned``, ``shared`` or ``all``.
    :param page: The ``page`` query parameter, as it arrived.
    :param page_size: The ``page_size`` query parameter, as it arrived.
    :param search: The ``search`` query parameter.
    :param ordering: The ``ordering`` query parameter.
    :param list_filter: The ``filter`` query parameter.
    :param tags: The ``tag`` query parameters, cleaned with :func:`~smarter.apps.core.platform.pagination.clean_query_values`.
    :param annotations: The ``annotation`` query parameters, cleaned the same way.
    :returns: The list api's response, as JSON-compatible values.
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
