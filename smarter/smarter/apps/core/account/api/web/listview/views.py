""":class:`SmarterListApiView`, the base class of the list apis of the web console's resource lists."""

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
"""The ownership filters that a list api accepts, as the last segment of its url."""

LISTVIEW_OWNER_RELATIONS = ("user_profile__user", "user_profile__account")
"""The relations of every owned resource that its serializer reads, joined into the list's query."""


# pylint: disable=W2301
class OwnershipManager(Protocol):
    """
    The manager of a resource that a list api lists: it filters the resources by who may see them.

    E.g. the manager of every MetaDataWithOwnershipModel, and SmarterAuthToken's.
    """

    def owned_by(self, user: User) -> models.QuerySet:
        """
        Return the resources that the user owns.

        :param user: The user.
        :returns: The resources that the user owns.
        """
        ...

    def shared_with(self, user: User) -> models.QuerySet:
        """
        Return the resources that the user may read, but doesn't own.

        :param user: The user.
        :returns: The resources that are shared with the user.
        """
        ...

    def with_read_permission_for(self, user: User) -> models.QuerySet:
        """
        Return the resources that the user may read.

        :param user: The user.
        :returns: The resources that the user owns or that are shared with them.
        """
        ...


def _is_relation(model: type[models.Model], name: str) -> bool:
    """Whether ``model`` has a field named ``name`` that is a relation, e.g. a taggit ``tags`` manager."""
    # pylint: disable=protected-access
    try:
        return bool(model._meta.get_field(name).is_relation)
    except FieldDoesNotExist:
        return False


class SmarterListApiView(SmarterAuthenticatedNeverCachedWebView):
    """
    The base class of the list apis of the web console's React list views.

    It is part of Smarter's Django-React integration
    (:doc:`/smarter-framework/developer-reference/react-integration`). Each subclass is routed in
    its app's ``api/web/urls.py``, under ``/api/web/<app label>/listview/`` (see
    :mod:`smarter.apps.backoffice.api.web`), and its list page's React app calls it.

    A list api returns one page of the resources that the authenticated user owns, that are
    shared with them, or both, as ``{"user": ..., "admin": ..., "objects": [...], "pagination": {...}}``.
    The page is cached per user (see :func:`cached_listview_page`), and ``?invalidate_cache=true``
    makes the user's cached pages of the list stale first, for the list's Refresh button.

    A subclass sets :attr:`model`, :attr:`serializer_class` and :attr:`listview_cache_kind`, and
    names the relations that its serializer reads in :attr:`select_related` and
    :attr:`prefetch_related`, so that a page costs a few queries, however many resources it has.
    The resource's owner and tags, when it has them, are always fetched with it, and the
    annotations of the page's resources are read in one query (see
    :func:`~smarter.apps.core.annotation.models.prefetch_annotations`).
    """

    model: ClassVar[type[models.Model]]
    """The resource, whose manager ``objects`` is an :class:`OwnershipManager`, e.g. a MetaDataWithOwnershipModel."""

    serializer_class: ClassVar[type[serializers.BaseSerializer]]
    """The serializer of the list's resources."""

    listview_cache_kind: ClassVar[str]
    """The list's name in the cache, as :func:`~smarter.lib.django.listview_cache.connect_listview_cache` invalidates it, e.g. ``LLMClient``."""

    sort_fields: ClassVar[Mapping[str, str]] = DEFAULT_SORT_FIELDS
    """
    The columns that the list may be sorted by.

    See :func:`~smarter.apps.core.platform.pagination.paginate_queryset`.
    """

    search_fields: ClassVar[Sequence[str]] = DEFAULT_SEARCH_FIELDS
    """The fields that a search matches."""

    filters: ClassVar[Optional[Mapping[str, Q]]] = None
    """The list's named filters, if it has any."""

    listview_label: ClassVar[Optional[str]] = None
    """
    The list's name, where it is shown outside its page, e.g. by the dashboard's search.

    Its model's plural verbose name, by default.
    """

    select_related: ClassVar[tuple[str, ...]] = ()
    """The forward relations that the serializer reads, besides the owner's."""

    prefetch_related: ClassVar[tuple[Union[str, Prefetch], ...]] = ()
    """The reverse and many-to-many relations that the serializer reads, besides the tags."""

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
        Return the class's dotted path, by which :func:`cached_listview_page` imports it.

        :returns: The class's module and qualified name, e.g. ``smarter.apps.backoffice.guardrail.views.GuardrailListApiView``.
        """
        return f"{cls.__module__}.{cls.__qualname__}"

    @classmethod
    def get_queryset(cls, user: User, ownership_filter: str) -> models.QuerySet:
        """
        Return the resources of the list that the user may see, with the relations that the serializer reads.

        :param user: The authenticated user.
        :param ownership_filter: ``owned``, ``shared`` or ``all``.
        :returns: The resources, newest first.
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
        Build one page of the list api's response, from the database.

        The serializer gets a :class:`ListviewPageRequest`, whose user is the user profile's.
        The result is passed through JSON, so that the cache stores plain values, not the
        serializer's ``ReturnDict``, which refers to the serializer.

        :param user_profile: The authenticated user's UserProfile.
        :param ownership_filter: ``owned``, ``shared`` or ``all``.
        :param page: The ``page`` query parameter.
        :param page_size: The ``page_size`` query parameter.
        :param search: The ``search`` query parameter.
        :param ordering: The ``ordering`` query parameter.
        :param list_filter: The ``filter`` query parameter.
        :param tags: Tags that every resource must have.
        :param annotations: An annotation selector's requirements, e.g. ``acme.com/crm-id=A-1``.
        :returns: ``{"user": ..., "admin": ..., "objects": [...], "pagination": {...}}``.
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
        Return the same json as a POST, so that the list api can be browsed.

        :param request: The request.
        :param args: Passed to :meth:`post`.
        :param kwargs: Passed to :meth:`post`.
        :returns: The response of :meth:`post`.
        """
        return self.post(request, *args, **kwargs)

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:  # pylint: disable=W0613
        """
        Return one page of the list's resources, which the user owns, are shared with them, or both.

        :param request: The request. Its query parameters are ``page``, ``page_size``, ``search``,
            ``ordering``, ``filter``, ``tag`` and ``annotation`` (both repeatable) and
            ``invalidate_cache``, all optional.
        :param kwargs: ``ownership_filter``, from the url: ``owned``, ``shared`` or ``all`` (the default).
        :returns: The page, or a 400 response for an unknown ownership filter.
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
