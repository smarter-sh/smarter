"""
The api of the web console's resource lists: return one page of the resources that a user may see.

:class:`SmarterListApiView` is the base class of each list's api, and does all of the work: it selects the resources
by who owns them, applies the search, the filters and the order, serializes one page, and caches it. An app's subclass
names the model, the serializer and the relations to fetch. :class:`OwnershipManager` is what the model's manager must
provide.

See :mod:`smarter.apps.core.account.api.web.listview` for an example of a list, and for how its pages are cached.
"""

from http import HTTPStatus
from typing import (
    TYPE_CHECKING,
    ClassVar,
    Mapping,
    Optional,
    Protocol,
    Sequence,
    Union,
)

from django.contrib.auth.models import User
from django.core.exceptions import FieldDoesNotExist
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models
from django.db.models import Prefetch, Q
from django.http import HttpRequest, JsonResponse
from rest_framework import serializers

from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.apps.core.platform.pagination import (
    DEFAULT_SEARCH_FIELDS,
    DEFAULT_SORT_FIELDS,
    MAX_LIST_ANNOTATIONS,
    MAX_LIST_TAGS,
    clean_query_values,
    has_field,
    paginate_queryset,
)
from smarter.common.enum import SmarterResourceOwnershipFilterEnum
from smarter.lib import json, logging
from smarter.lib.django.listview_cache import (
    LISTVIEW_CACHE_ALL,
    listview_cache_generation,
)
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .cache import ListviewPageRequest, cached_listview_page

if TYPE_CHECKING:
    from smarter.apps.core.account.models import UserProfile

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.CACHE_LOGGING])

OWNERSHIP_FILTERS = (
    SmarterResourceOwnershipFilterEnum.OWNED,
    SmarterResourceOwnershipFilterEnum.SHARED,
    SmarterResourceOwnershipFilterEnum.ALL,
)
"""The values that the last segment of a list's URL may have: ``owned``, ``shared`` or ``all``."""

LISTVIEW_OWNER_RELATIONS = ("user_profile__user", "user_profile__account")
"""The relations to a resource's owner that its serializer reads, joined into the list's query if the model has them."""


# pylint: disable=W2301
class OwnershipManager(Protocol):
    """
    The interface of a manager whose resources a list can show: it selects those that a user owns, or may read.

    :meth:`SmarterListApiView.get_queryset` calls one of the three methods, for the ``owned``, ``shared`` and ``all``
    ownership filters. The manager of every model that inherits from
    :class:`~smarter.apps.core.account.models.MetaDataWithOwnershipModel` has them, for example that of
    :class:`~smarter.apps.core.drf.models.SmarterAuthToken`. The class is only for type checking: a manager needn't
    inherit from it.
    """

    def owned_by(self, user: User) -> models.QuerySet:
        """
        Return the resources that a user owns.

        :param user: The user.
        :returns: The resources.
        """
        ...

    def shared_with(self, user: User) -> models.QuerySet:
        """
        Return the resources that a user may read but doesn't own.

        :param user: The user.
        :returns: The resources.
        """
        ...

    def with_read_permission_for(self, user: User) -> models.QuerySet:
        """
        Return the resources that a user may read, whether they own them or not.

        :param user: The user.
        :returns: The resources.
        """
        ...


def _is_relation(model: type[models.Model], name: str) -> bool:
    """
    Return whether a model has a relation with some name, such as the ``tags`` of a model that can be tagged.

    :param model: The model.
    :param name: The field's name.
    :returns: True if the model has the field and it is a relation.
    """
    # pylint: disable=protected-access
    try:
        return bool(model._meta.get_field(name).is_relation)
    except FieldDoesNotExist:
        return False


class SmarterListApiView(SmarterAuthenticatedNeverCachedWebView):
    """
    Return one page of a resource list: the resources that the user owns, those that are shared with them, or both.

    Each kind of resource has a subclass, such as ``GuardrailListApiView``, whose URLs its app defines in
    ``api/web/urls.py``, under ``/api/web/<app>/listview/``. The console's list page calls it when it opens, and when
    the user searches, filters, sorts or turns the page. The console's search and the user data export read the same
    lists, through :func:`~smarter.apps.core.account.api.web.listview.registry.listview_registry`.

    The response has this form, where ``user`` is the signed-in user's profile and ``admin`` that of the platform's
    administrator:

    .. code-block:: text

        {"user": {...}, "admin": {...}, "objects": [...], "pagination": {...}}

    **Subclasses**

    A subclass must set :attr:`model`, :attr:`serializer_class` and :attr:`listview_cache_kind`. It should name the
    relations that its serializer reads in :attr:`select_related` and :attr:`prefetch_related`, so that a page takes a
    few queries, however many resources it has. The owner and the tags are always fetched, and so are the page's
    annotations, in one query: see :func:`~smarter.apps.core.annotation.models.prefetch_annotations`.

    **Caching**

    A page is cached for each user: see :func:`cached_listview_page`. A page can therefore be out of date if something
    that it shows changes without a signal. The list's Refresh button sends ``invalidate_cache=true``, which rebuilds
    the user's pages of the list.

    The view is part of Smarter's Django-React integration. See
    :doc:`/smarter-framework/developer-reference/react-integration`.
    """

    model: ClassVar[type[models.Model]]
    """The model of the list's resources.

    Its manager, ``objects``, must be an :class:`OwnershipManager`.
    """

    serializer_class: ClassVar[type[serializers.BaseSerializer]]
    """The serializer that turns each resource into a row of the response."""

    listview_cache_kind: ClassVar[str]
    """
    The list's name in the cache, e.g. ``LLMClient``.

    It must be the name that the app passes to :func:`~smarter.lib.django.listview_cache.connect_listview_cache`. With
    another one, the cached pages wouldn't be replaced when a resource changes.
    """

    sort_fields: ClassVar[Mapping[str, str]] = DEFAULT_SORT_FIELDS
    """
    The columns by which the user can sort the list, each with the model field that it stands for.

    See :func:`~smarter.apps.core.platform.pagination.paginate_queryset`.
    """

    search_fields: ClassVar[Sequence[str]] = DEFAULT_SEARCH_FIELDS
    """The model fields in which the ``search`` query parameter is looked for."""

    filters: ClassVar[Optional[Mapping[str, Q]]] = None
    """The conditions that the ``filter`` query parameter can choose from, by name.

    None if the list has no filters.
    """

    listview_label: ClassVar[Optional[str]] = None
    """
    The list's name outside its own page, such as in the results of the dashboard's search.

    None means the model's plural verbose name.
    """

    select_related: ClassVar[tuple[str, ...]] = ()
    """The foreign keys that the serializer reads, besides those of the owner.

    They are joined into the list's query.
    """

    prefetch_related: ClassVar[tuple[Union[str, Prefetch], ...]] = ()
    """
    The reverse and many-to-many relations that the serializer reads, besides the tags.

    Each takes one query per page.
    """

    @property
    def formatted_class_name(self) -> str:
        """
        Return a formatted string of the class name for logging purposes.

        :returns: The subclass's module, formatted, then its name and instance id.
        """
        return f"{self.formatted_text(self.__class__.__module__)}.{self.__class__.__name__}[{id(self)}]"

    @classmethod
    def view_path(cls) -> str:
        """
        Return the dotted path of the class, by which :func:`cached_listview_page` imports it.

        :returns: The module and the qualified name, e.g.
            ``smarter.apps.backoffice.guardrail.views.GuardrailListApiView``.
        """
        return f"{cls.__module__}.{cls.__qualname__}"

    @classmethod
    def get_queryset(cls, user: User, ownership_filter: str) -> models.QuerySet:
        """
        Return the resources of the list that a user may see, with the relations that the serializer reads.

        :param user: The signed-in user.
        :param ownership_filter: ``owned``, ``shared`` or ``all``.
        :returns: The resources, the most recently updated first.
        """
        manager: OwnershipManager = getattr(cls.model, "objects")
        if ownership_filter == SmarterResourceOwnershipFilterEnum.OWNED:
            queryset = manager.owned_by(user)
        elif ownership_filter == SmarterResourceOwnershipFilterEnum.SHARED:
            queryset = manager.shared_with(user)
        else:
            queryset = manager.with_read_permission_for(user)
        # every MetaDataWithOwnershipModel has an owner and tags, but another model may have neither.
        owner_relations = [lookup for lookup in LISTVIEW_OWNER_RELATIONS if has_field(cls.model, lookup)]
        tags: list[str] = []
        if _is_relation(cls.model, "tags"):
            tags = ["tags"]
        queryset = queryset.select_related(*owner_relations, *cls.select_related)
        queryset = queryset.prefetch_related(*tags, *cls.prefetch_related)
        queryset = queryset.order_by("-updated_at")
        return queryset

    @classmethod
    def build_page(  # pylint: disable=R0913,R0914,R0917
        cls,
        user_profile: "UserProfile",
        ownership_filter: str,
        page: Optional[str] = None,
        page_size: Optional[str] = None,
        search: str = "",
        ordering: str = "",
        list_filter: str = "",
        tags: Sequence[str] = (),
        annotations: Sequence[str] = (),
    ) -> SmarterDictType:
        """
        Build one page of the list from the database, without the cache.

        The serializer receives a :class:`ListviewPageRequest`, because the page will be returned to other requests as
        well. The result is converted to JSON and back, so that the cache stores plain values. The serializer's own
        ``ReturnDict`` has a reference to the serializer.

        :param user_profile: The signed-in user's profile.
        :param ownership_filter: ``owned``, ``shared`` or ``all``.
        :param page: The ``page`` query parameter.
        :param page_size: The ``page_size`` query parameter.
        :param search: The ``search`` query parameter.
        :param ordering: The ``ordering`` query parameter.
        :param list_filter: The ``filter`` query parameter.
        :param tags: The tags that a resource must have, all of them.
        :param annotations: The requirements that a resource's annotations must meet, e.g. ``acme.com/crm-id=A-1``.
        :returns: The response, with ``user``, ``admin``, ``objects`` and ``pagination``.
        """
        # pylint: disable=C0415
        from smarter.apps.core.account.caching import smarter_cached_objects
        from smarter.apps.core.account.serializers import UserProfileSerializer
        from smarter.apps.core.annotation.models import prefetch_annotations

        objects, pagination = paginate_queryset(
            cls.get_queryset(user_profile.user, ownership_filter),
            page=page,
            page_size=page_size,
            search=search,
            ordering=ordering,
            list_filter=list_filter,
            search_fields=cls.search_fields,
            sort_fields=cls.sort_fields,
            filters=cls.filters,
            tags=tags,
            annotations=annotations,
        )
        # the serializer shows each resource's annotations, which aren't a relation to prefetch.
        prefetch_annotations(objects)
        request = ListviewPageRequest(user_profile.user)
        response = {
            "user": UserProfileSerializer(user_profile).data,
            "admin": UserProfileSerializer(smarter_cached_objects.smarter_admin_user_profile).data,
            "objects": cls.serializer_class(objects, many=True, context={"request": request}).data,
            "pagination": pagination,
        }
        return json.loads(json.dumps(response, cls=DjangoJSONEncoder))

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the same response as :meth:`post`, so that a developer can open the list's api in a browser.

        :param request: The request.
        :param args: Passed to :meth:`post`.
        :param kwargs: Passed to :meth:`post`.
        :returns: The response of :meth:`post`.
        """
        return self.post(request, *args, **kwargs)

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:  # pylint: disable=W0613
        """
        Return one page of the list.

        :param request: The request. Its query parameters are all optional: ``page``, ``page_size``, ``search``,
            ``ordering``, ``filter``, ``tag`` and ``annotation``, which can be repeated, and ``invalidate_cache``.
        :param args: Unused.
        :param kwargs: The URL's ``ownership_filter``: ``owned``, ``shared`` or ``all``, which is the default.
        :returns: The page, as JSON; or ``400`` for an unknown ownership filter.
        """
        ownership_filter = kwargs.get("ownership_filter")
        if not ownership_filter:
            ownership_filter = SmarterResourceOwnershipFilterEnum.ALL
        if ownership_filter not in OWNERSHIP_FILTERS:
            logger.warning(
                "Received an invalid ownership_filter value: %s. Must be one of 'owned', 'shared', or 'all'.",
                ownership_filter,
            )
            return JsonResponse(
                {"error": "Invalid ownership_filter. Must be one of 'owned', 'shared', or 'all'."},
                status=HTTPStatus.BAD_REQUEST,
            )

        kind = self.listview_cache_kind
        user_profile_id = self.user_profile.id  # type: ignore[union-attr]
        invalidate_cache = request.GET.get("invalidate_cache", "false")
        if invalidate_cache.lower() == "true":
            listview_cache_generation.invalidate(kind, user_profile_id)

        logger.debug(
            "ownership_filter=%s, query=%s, user_profile=%s",
            ownership_filter,
            request.GET.dict(),
            user_profile_id,
        )
        response = cached_listview_page(
            self.view_path(),
            kind_generation=listview_cache_generation(kind, None),
            user_generation=listview_cache_generation(kind, user_profile_id),
            all_generation=listview_cache_generation(LISTVIEW_CACHE_ALL, None),
            user_profile_id=user_profile_id,
            ownership_filter=ownership_filter,
            page=request.GET.get("page"),
            page_size=request.GET.get("page_size"),
            search=request.GET.get("search", ""),
            ordering=request.GET.get("ordering", ""),
            list_filter=request.GET.get("filter", ""),
            # tuples of plain strings, so that they are part of the page's cache key.
            tags=clean_query_values(request.GET.getlist("tag"), MAX_LIST_TAGS),
            annotations=clean_query_values(request.GET.getlist("annotation"), MAX_LIST_ANNOTATIONS),
        )
        return JsonResponse(response)
