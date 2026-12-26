"""
Pages, search, filters and sorting for the lists of the web console and the API.

An account can have thousands of Secrets, LLMClients or journal entries. A browser can't show them all at once, and a
person who looks for one of them wants to type part of its name. Every resource list of the web console therefore works
in the same way: it shows one page, and can be searched, filtered, narrowed by tags and annotations, and sorted. This
module does that work on the server, so that a new list gets all of it from one function call.

The work has to happen in the database. The browser has only one page, so if it sorted the rows itself, it would sort
only those, and leave the others where they were, on the other pages.

**What it provides**

- :func:`paginate_listview` reads the query parameters of a request, and returns the page and its description. A view
  normally calls this one.
- :func:`paginate_queryset` does the same with the values themselves, for a caller that has no request, such as a view
  that builds a page for the cache.
- :class:`ListViewPagination` is the description of the page, which the response contains as ``pagination``.
- :func:`search_queryset`, :func:`filter_queryset`, :func:`tag_queryset`, :func:`annotate_queryset` and
  :func:`sort_queryset` are the single steps.
- :data:`DEFAULT_SORT_FIELDS` and :data:`DEFAULT_SEARCH_FIELDS` suit any resource that has a name and a description.

**How it works**

For example, a user types ``homework`` in the search box of the Guardrail list, and sorts it by name. The browser
requests ``?search=homework&ordering=name``. A list view answers with:

.. code-block:: python

    SORT_FIELDS = {**DEFAULT_SORT_FIELDS, "stage": "stage"}

    page, pagination = paginate_listview(request, qs.order_by("-updated_at"), sort_fields=SORT_FIELDS)
    return JsonResponse(
        {
            "objects": GuardrailSerializer(page, many=True, context={"request": request}).data,
            "pagination": pagination,
        }
    )

The list shows the first 25 Guardrails whose name or description contains the word. ``pagination`` tells it how many
there are in all, and which columns can be sorted.

**Rules**

- An invalid query parameter is never an error. The list uses the default instead, and the description of the page says
  what was applied.
- The caller chooses the rows that the user may see. This module only narrows them.
- A page has 25 resources, and at most 100 if the request asks for more.

**Where the rest is**

- The base class of the resource lists' API views, with its cache, is in
  :mod:`smarter.apps.core.account.api.web.listview.views`.
- The syntax of the annotation selectors is in :mod:`smarter.apps.core.annotation.selectors`.
"""

from types import MappingProxyType
from typing import Any, Mapping, Optional, Sequence

from django.core.exceptions import FieldDoesNotExist
from django.core.paginator import Page, Paginator
from django.db.models import F, Model, Q, QuerySet
from django.http import HttpRequest
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from smarter.lib.typing import SmarterDictType

DEFAULT_PAGE_SIZE = 25
"""The resources of a page, unless the list asks for another number."""

MAX_PAGE_SIZE = 100
"""The most resources that a page may have."""

MAX_SEARCH_LENGTH = 255
"""The longest search, in characters.

A longer one is truncated.
"""

DEFAULT_SEARCH_FIELDS = ("name", "description")
"""The fields that a search matches, of the MetaDataModel that every Smarter resource inherits."""

DEFAULT_SORT_FIELDS: Mapping[str, str] = MappingProxyType(
    {
        "name": "name",
        "description": "description",
        "createdAt": "created_at",
        "updatedAt": "updated_at",
    }
)
"""The columns that a list may be sorted by, of the MetaDataModel that every Smarter resource inherits.

Each key is a column's name in the list api's response, in camelCase, as the ``ordering`` query
parameter names it. Each value is the field that sorts it, in the queryset's lookup syntax, such as
``"api_key__name"`` for a related resource's name.

It is read-only, since it is every list's default: a list adds its own columns to a copy, e.g.
``{**DEFAULT_SORT_FIELDS, "stage": "stage"}``.
"""


class ListViewPagination(BaseModel):
    """
    Describes one page of a list: where the page is in the whole list, and how the list was narrowed and sorted.

    A client shows a long list one page at a time. This object, which accompanies the page in the response, is what the
    client needs to draw the page numbers, the search box and the column headers, and to request the next page. It is
    the ``pagination`` of the Smarter Journal's REST API, and of the lists of the web console.

    Every value is what the server actually applied. If a request names a filter or a column that the list doesn't have,
    the server ignores it, and the field here is empty.

    **Fields**

    - ``page``, ``pageSize`` and ``numPages``: the number of this page, from 1, how many resources a page holds, and how
      many pages there are.
    - ``count``: how many resources match, on all the pages together.
    - ``search``: the text that was searched for.
    - ``ordering`` and ``sortFields``: the column that sorts the list, with a minus sign for descending order, and the
      columns that can sort it.
    - ``filter`` and ``filters``: the named filter that was applied, and the filters that the list offers.
    - ``tags`` and ``annotations``: the tags and annotation requirements that every listed resource meets.
    - ``annotationError``: why the annotation selector is invalid. In that case it wasn't applied, and the list isn't
      narrowed by it.

    For example, the second page of a list of 61 resources, sorted by name in descending order::

        {
            "page": 2, "pageSize": 25, "numPages": 3, "count": 61,
            "search": "", "ordering": "-name", "sortFields": ["createdAt", "name"],
            "filter": "", "filters": [], "tags": [], "annotations": [], "annotationError": ""
        }
    """

    model_config = ConfigDict(
        extra="forbid",
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
    )

    page: int = Field(..., ge=1, description="The page's number, from 1.")
    page_size: int = Field(..., ge=1, le=MAX_PAGE_SIZE, description="The most resources that a page has.")
    num_pages: int = Field(..., ge=1, description="The number of pages.")
    count: int = Field(..., ge=0, description="The number of resources that match the search, on every page.")
    search: str = Field("", description="The search, or an empty string.")
    ordering: str = Field(
        "", description="The column that sorts the list, e.g. -createdAt, or an empty string for the default order."
    )
    sort_fields: list[str] = Field(default_factory=list, description="The columns that the list may be sorted by.")
    filter: str = Field(
        "", description="The named filter that narrows the list, e.g. pending, or an empty string for none."
    )
    filters: list[str] = Field(default_factory=list, description="The named filters that the list offers.")
    tags: list[str] = Field(
        default_factory=list, description="The tags that every resource of the list has, e.g. production."
    )
    annotations: list[str] = Field(
        default_factory=list,
        description="The annotation selector's requirements that every resource matches, e.g. acme.com/crm-id=A-1.",
    )
    annotation_error: str = Field(
        "", description="Why the annotation selector is invalid, in which case it is not applied, or an empty string."
    )


def positive_int(value: Any, default: int, maximum: Optional[int] = None) -> int:
    """
    Return an integer query parameter, from 1 up to ``maximum``, if any, or else ``default``.

    :param value: The query parameter, a string such as ``"2"``, or ``None`` if it is missing.
    :param default: The value for a missing, invalid, or out of range parameter.
    :param maximum: The largest value allowed, if any.
    :returns: The parameter as an integer, or ``default``.
    """
    try:
        retval = int(value)
    except (TypeError, ValueError):
        return default
    if retval < 1 or (maximum is not None and retval > maximum):
        return default
    return retval


def search_queryset(queryset: QuerySet, search: str, search_fields: Sequence[str] = DEFAULT_SEARCH_FIELDS) -> QuerySet:
    """
    Return the resources of ``queryset`` for which one of ``search_fields`` contains ``search``, ignoring case.

    Fields that the queryset's model does not have are ignored. An empty search, or one with no field to match, returns
    the queryset unchanged.

    :param queryset: The resources to search.
    :param search: The text to search for.
    :param search_fields: The names of the fields to search.
    :returns: The matching resources.
    """
    search = search.strip()[:MAX_SEARCH_LENGTH]
    if not search:
        return queryset
    condition = Q()
    # pylint: disable=protected-access
    for field in search_fields:
        try:
            queryset.model._meta.get_field(field)
        except FieldDoesNotExist:
            continue
        condition |= Q(**{f"{field}__icontains": search})
    if not condition:
        return queryset
    return queryset.filter(condition)


def filter_queryset(queryset: QuerySet, name: str, filters: Mapping[str, Q]) -> tuple[QuerySet, str]:
    """
    Return the resources of ``queryset`` that match the named filter of ``filters``, e.g. ``"pending"``.

    A list offers its own named filters, so that a link can open it narrowed, e.g. the dashboard's pending deployments
    link opens the LLMClient list with ``?filter=pending``. An empty or unknown name leaves the queryset unchanged, as
    an unknown ordering does.

    :param queryset: The resources to filter.
    :param name: The filter's name, as the ``filter`` query parameter gives it.
    :param filters: The list's named filters, and the conditions that they apply.
    :returns: The matching resources, and the name of the filter that applied: ``name``, or an empty string if none did.
    """
    name = name.strip()
    if not name:
        return queryset, ""
    condition = filters.get(name)
    if condition is None:
        return queryset, ""
    filtered = queryset.filter(condition)
    return filtered, name


MAX_LIST_TAGS = 10
"""The most tags that a list may be narrowed by.

More are ignored.
"""

MAX_LIST_ANNOTATIONS = 10
"""The most annotation selector requirements that a list may be narrowed by.

More are ignored.
"""


def clean_query_values(values: Optional[Sequence[str]], maximum: int) -> tuple[str, ...]:
    """
    Return the distinct, non-empty values of a repeated query parameter, e.g. ``?tag=a&tag=b``, in order.

    :param values: The parameter's values, as ``QueryDict.getlist()`` returns them, or None.
    :param maximum: The most values to keep. More are ignored.
    :returns: The values, stripped, without duplicates.
    """
    retval: list[str] = []
    if not values:
        return ()
    for value in values:
        if not value:
            continue
        cleaned = value.strip()
        cleaned = cleaned[:MAX_SEARCH_LENGTH]
        if not cleaned:
            continue
        if cleaned in retval:
            continue
        retval.append(cleaned)
    kept = retval[:maximum]
    return tuple(kept)


def tag_condition(model: type[Model], tag: str) -> Optional[Q]:
    """
    Return the condition that a resource of ``model`` has the tag ``tag``, or None if the model has no tags.

    The tags are a django-taggit relation, whose tag names are matched exactly.

    :param model: The resources' model.
    :param tag: The tag, e.g. ``production``.
    :returns: The condition, or None.
    """
    # pylint: disable=protected-access
    try:
        field = model._meta.get_field("tags")
    except FieldDoesNotExist:
        return None
    if field.is_relation:
        return Q(tags__name=tag)
    return None


def tag_queryset(queryset: QuerySet, tags: Sequence[str]) -> tuple[QuerySet, list[str]]:
    """
    Return the resources of ``queryset`` that have every tag of ``tags``, e.g. ``["production"]``.

    See :func:`tag_condition`. A model without tags has no resource with a tag.

    :param queryset: The resources to filter.
    :param tags: The tags.
    :returns: The matching resources, and the tags that applied.
    """
    if not tags:
        return queryset, []
    for tag in tags:
        condition = tag_condition(queryset.model, tag)
        if condition is None:
            queryset = queryset.none()
        else:
            queryset = queryset.filter(condition)
    return queryset, list(tags)


def annotate_queryset(queryset: QuerySet, annotations: Sequence[str]) -> tuple[QuerySet, list[str], str]:
    """
    Return the resources of ``queryset`` that match every requirement of an annotation selector.

    See :mod:`smarter.apps.core.annotation.selectors`. An invalid selector is reported, not raised, so that the list
    still shows its resources while the user corrects it.

    :param queryset: The resources to filter.
    :param annotations: The selector's requirements, e.g. ``["acme.com/crm-id=A-1", "!acme.com/archived"]``.
    :returns: The matching resources, the requirements that applied, and why the selector is invalid, or an empty
        string.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.core.annotation.selectors import filter_by_annotations
    from smarter.apps.core.annotation.validation import SmarterAnnotationError

    if not annotations:
        return queryset, [], ""
    try:
        filtered = filter_by_annotations(queryset, list(annotations))
    except SmarterAnnotationError as e:
        return queryset, [], e.message
    applied = list(annotations)
    return filtered, applied, ""


def has_field(model: type[Model], lookup: str) -> bool:
    """
    Return whether ``model`` has the field that ``lookup`` names, following relations, e.g. ``"api_key__name"``.

    :param model: The model whose field to look up.
    :param lookup: A field name, or a path of field names joined by ``__``.
    :returns: True if every field of the path exists.
    """
    # pylint: disable=protected-access
    for name in lookup.split("__"):
        if model is None:
            return False
        try:
            field = model._meta.get_field(name)
        except FieldDoesNotExist:
            return False
        model = field.related_model  # type: ignore[assignment]
    return True


def sortable_fields(queryset: QuerySet, sort_fields: Mapping[str, str] = DEFAULT_SORT_FIELDS) -> dict[str, str]:
    """
    Return the columns of ``sort_fields`` that the queryset can be sorted by.

    :param queryset: The resources to sort.
    :param sort_fields: The columns that the list may be sorted by, and the fields that sort them.
    :returns: Those of ``sort_fields`` whose field the model has, or the queryset annotates.
    """
    retval: dict[str, str] = {}
    for column, lookup in sort_fields.items():
        if lookup in queryset.query.annotations or has_field(queryset.model, lookup):
            retval[column] = lookup
    return retval


def sort_queryset(
    queryset: QuerySet, ordering: str, sort_fields: Mapping[str, str] = DEFAULT_SORT_FIELDS
) -> tuple[QuerySet, str]:
    """
    Return the resources of ``queryset``, sorted by the column that ``ordering`` names.

    ``ordering`` is a column of ``sort_fields``, such as ``"name"``, or, to sort it in descending order, the column
    after a minus sign, such as ``"-name"``. Empty values sort after the others, in either direction. An empty or
    unknown ordering leaves the queryset's own order.

    The resources' primary key breaks ties, so that resources whose column has the same value, e.g. the same stage, are
    in the same order on every request. Otherwise the database could return them in a different order for each page, and
    a resource could appear on two pages, or on none.

    :param queryset: The resources to sort, in their default order.
    :param ordering: The column to sort by, optionally after a minus sign.
    :param sort_fields: The columns that the list may be sorted by, and the fields that sort them.
    :returns: The sorted resources, and the ordering that sorted them: ``ordering``, or an empty string if the queryset
        kept its own order.
    """
    ordering = ordering.strip()
    descending = ordering.startswith("-")
    column = ordering[1:] if descending else ordering
    lookup = sortable_fields(queryset, sort_fields).get(column)
    if not lookup:
        if queryset.query.order_by:
            queryset = queryset.order_by(*queryset.query.order_by, "-pk")
        return queryset, ""
    if descending:
        return queryset.order_by(F(lookup).desc(nulls_last=True), "-pk"), ordering
    return queryset.order_by(F(lookup).asc(nulls_last=True), "pk"), ordering


def paginate_queryset(
    queryset: QuerySet,
    page: Optional[str] = None,
    page_size: Optional[str] = None,
    search: str = "",
    ordering: str = "",
    list_filter: str = "",
    search_fields: Sequence[str] = DEFAULT_SEARCH_FIELDS,
    sort_fields: Mapping[str, str] = DEFAULT_SORT_FIELDS,
    filters: Optional[Mapping[str, Q]] = None,
    tags: Sequence[str] = (),
    annotations: Sequence[str] = (),
) -> tuple[Page, SmarterDictType]:
    """
    Return one page of a list API's resources, which match its search, and a description of the page.

    The parameters are the list API's query parameters, as they arrived, so that a cached page can be built again from
    them without the request. See :func:`paginate_listview` for their meaning.

    :param queryset: The resources that the user may list, in their default order.
    :param page: The page's number, from 1. A page past the last is the last, and an invalid one is the first.
    :param page_size: The resources of a page, up to :data:`MAX_PAGE_SIZE`. :data:`DEFAULT_PAGE_SIZE` if invalid.
    :param search: Text that one of ``search_fields`` contains, ignoring case.
    :param ordering: The column of ``sort_fields`` to sort by, e.g. ``name``, or ``-name``. See :func:`sort_queryset`.
    :param list_filter: The name of one of ``filters``, e.g. ``pending``. See :func:`filter_queryset`.
    :param search_fields: The names of the fields that a search matches.
    :param sort_fields: The columns that the list may be sorted by, and the fields that sort them.
    :param filters: The list's named filters, and the conditions that they apply. None offers none.
    :param tags: Tags that every resource must have. See :func:`tag_queryset`.
    :param annotations: An annotation selector's requirements. See :func:`annotate_queryset`.
    :returns: The page, and its description, a dumped :class:`ListViewPagination`.
    """
    search = search or ""
    search = search.strip()
    search = search[:MAX_SEARCH_LENGTH]
    size = positive_int(page_size, DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE)
    filters = filters or {}
    queryset, applied_filter = filter_queryset(queryset, list_filter or "", filters)
    queryset, applied_tags = tag_queryset(queryset, clean_query_values(tags, MAX_LIST_TAGS))
    queryset, applied_annotations, annotation_error = annotate_queryset(
        queryset, clean_query_values(annotations, MAX_LIST_ANNOTATIONS)
    )
    queryset, applied_ordering = sort_queryset(queryset, ordering or "", sort_fields)
    searched = search_queryset(queryset, search, search_fields)
    paginator = Paginator(searched, size)
    page_number = positive_int(page, 1)
    # get_page() returns the last page for a page past it, and the first for an invalid one.
    result = paginator.get_page(page_number)
    pagination = ListViewPagination(
        page=result.number,
        page_size=size,
        num_pages=paginator.num_pages,
        count=paginator.count,
        search=search,
        ordering=applied_ordering,
        sort_fields=sorted(sortable_fields(queryset, sort_fields)),
        filter=applied_filter,
        filters=sorted(filters),
        tags=applied_tags,
        annotations=applied_annotations,
        annotation_error=annotation_error,
    )
    description = pagination.model_dump(mode="json")
    return result, description


def paginate_listview(
    request: HttpRequest,
    queryset: QuerySet,
    search_fields: Sequence[str] = DEFAULT_SEARCH_FIELDS,
    sort_fields: Mapping[str, str] = DEFAULT_SORT_FIELDS,
    filters: Optional[Mapping[str, Q]] = None,
) -> tuple[Page, SmarterDictType]:
    """
    Return the page of a list that a request asks for, and a description of the page.

    The request's query parameters are all optional:

    - ``page``: from 1. A page past the last is the last, and an invalid one is the first.
    - ``page_size``: up to :data:`MAX_PAGE_SIZE`. :data:`DEFAULT_PAGE_SIZE` if invalid.
    - ``search``: text that one of ``search_fields`` contains, ignoring case.
    - ``ordering``: the column of ``sort_fields`` to sort by, e.g. ``name``, or ``-name`` to sort it in descending
      order. Without one, the resources keep the queryset's order. See :func:`sort_queryset`.
    - ``filter``: the name of one of ``filters``, e.g. ``pending``. See :func:`filter_queryset`.
    - ``tag``, repeatable: a tag that every resource must have. See :func:`tag_queryset`.
    - ``annotation``, repeatable: an annotation selector's requirement, e.g. ``acme.com/crm-id=A-1``. See
      :func:`annotate_queryset`.

    :param request: The list API's request.
    :param queryset: The resources that the user may list, in their default order.
    :param search_fields: The names of the fields that a search matches.
    :param sort_fields: The columns that the list may be sorted by, and the fields that sort them. See
        :data:`DEFAULT_SORT_FIELDS`.
    :param filters: The list's named filters, and the conditions that they apply, e.g.
        ``{"pending": Q(deployed=False)}``. None offers none.
    :returns: The page, and its description for the response, a dumped :class:`ListViewPagination`.
    """
    return paginate_queryset(
        queryset,
        page=request.GET.get("page"),
        page_size=request.GET.get("page_size"),
        search=request.GET.get("search", ""),
        ordering=request.GET.get("ordering", ""),
        list_filter=request.GET.get("filter", ""),
        search_fields=search_fields,
        sort_fields=sort_fields,
        filters=filters,
        tags=request.GET.getlist("tag"),
        annotations=request.GET.getlist("annotation"),
    )


__all__ = [
    "DEFAULT_PAGE_SIZE",
    "DEFAULT_SEARCH_FIELDS",
    "DEFAULT_SORT_FIELDS",
    "ListViewPagination",
    "MAX_LIST_ANNOTATIONS",
    "MAX_LIST_TAGS",
    "MAX_PAGE_SIZE",
    "MAX_SEARCH_LENGTH",
    "annotate_queryset",
    "clean_query_values",
    "filter_queryset",
    "has_field",
    "paginate_listview",
    "paginate_queryset",
    "positive_int",
    "search_queryset",
    "sort_queryset",
    "sortable_fields",
    "tag_condition",
    "tag_queryset",
]
