"""
Annotation selectors: how to find resources by their annotations.

Annotations connect resources to records in other systems, and a selector follows the connection back: it finds the
LLMClients of one customer, or the resources that nobody has assigned to a cost center. The CLI's ``get`` API, the
web console's lists and its search all accept selectors.

The syntax is that of Kubernetes label selectors. A selector is a list of requirements, such as
``acme.com/crm-account-id=A-10042`` or ``!acme.com/archived``, and a resource must meet all of them.
:class:`smarter.apps.core.annotation.contract.AnnotationRequirement` describes each form. Unlike in Kubernetes, several
requirements can't be written as one string, separated by commas, because the value of an annotation may contain a
comma.

**What it provides**

- :func:`filter_by_annotations` filters a queryset of resources. Most callers need only this function.
- :func:`model_with_annotation` returns all resources of a model that have an annotation.
- :func:`parse_annotation_requirement` and :func:`parse_annotation_selector` parse the text, and reject an invalid one.

**Example**

Find the LLMClients of a customer that aren't archived:

.. code-block:: python

    from smarter.apps.frontoffice.llmclient.models import LLMClient
    from smarter.apps.core.annotation.selectors import filter_by_annotations

    filter_by_annotations(LLMClient.objects.all(), ["acme.com/crm-account-id=A-10042", "!acme.com/archived"])

The functions don't check permissions. Pass a queryset that contains only what the user may read.
"""

from collections.abc import Iterable
from typing import Optional, TypeVar, Union

from django.db import models
from django.db.models.query import QuerySet

from .contract import AnnotationOperator, AnnotationRequirement
from .models import Annotation, annotation_content_type
from .validation import SmarterAnnotationError, validate_annotation_key

QuerySetType = TypeVar("QuerySetType", bound=QuerySet)

AnnotationSelector = Union[None, str, Iterable[Union[str, AnnotationRequirement]]]
"""One requirement, a list of them, or ``None`` for no requirement."""


def parse_annotation_requirement(requirement: str) -> AnnotationRequirement:
    """
    Parse one requirement, e.g. ``acme.com/crm-id=A-10042``.

    :param requirement: ``key``, ``!key``, ``key=value``, ``key==value`` or ``key!=value``.
    :raises SmarterAnnotationError: If the requirement or its key is invalid.
    :returns: The requirement.
    """
    text = requirement.strip()
    if not text:
        raise SmarterAnnotationError("An annotation selector requirement can't be empty.")
    if text.startswith("!"):
        return AnnotationRequirement(key=validate_annotation_key(text[1:].strip()), operator="not_exists")
    equals = text.find("=")
    if equals < 0:
        return AnnotationRequirement(key=validate_annotation_key(text), operator="exists")
    value = text[equals + 1 :]
    if equals > 0 and text[equals - 1] == "!":
        return AnnotationRequirement(
            key=validate_annotation_key(text[: equals - 1].strip()), operator="not_equals", value=value
        )
    if value.startswith("="):
        value = value[1:]
    return AnnotationRequirement(key=validate_annotation_key(text[:equals].strip()), operator="equals", value=value)


def parse_annotation_selector(selector: AnnotationSelector) -> list[AnnotationRequirement]:
    """
    Parse a selector into its requirements.

    Blank strings are skipped, because an empty query parameter means no requirement.

    :param selector: One requirement, a list of them, or ``None``.
    :returns: The requirements, empty for ``None``.
    :raises SmarterAnnotationError: If a requirement is invalid.
    """
    if selector is None:
        return []
    if isinstance(selector, str):
        selector = [selector]
    requirements = []
    for item in selector:
        if isinstance(item, AnnotationRequirement):
            requirements.append(item)
            continue
        if not isinstance(item, str):
            continue
        if not item.strip():
            continue
        requirement = parse_annotation_requirement(item)
        requirements.append(requirement)
    return requirements


def filter_by_annotations(queryset: QuerySetType, selector: AnnotationSelector) -> QuerySetType:
    """
    Return the resources of ``queryset`` that match every requirement of ``selector``.

    As in Kubernetes, ``key!=value`` also matches resources that don't have the key.

    :param queryset: Resources of one model, e.g. ``LLMClient.objects.with_read_permission_for(user)``.
    :param selector: One requirement, a list of them, or ``None``.
    :raises SmarterAnnotationError: If a requirement is invalid.
    :returns: The filtered queryset.
    """
    requirements = parse_annotation_selector(selector)
    if not requirements:
        return queryset
    content_type = annotation_content_type(queryset.model)
    for requirement in requirements:
        value: Optional[str] = None
        if requirement.operator in ("equals", "not_equals"):
            value = requirement.value
        matching = Annotation.objects.filter(content_type=content_type).with_key(requirement.key, value)
        object_ids = matching.object_ids_for(queryset.model)
        if requirement.operator in ("exists", "equals"):
            queryset = queryset.filter(pk__in=object_ids)
        else:
            queryset = queryset.exclude(pk__in=object_ids)
    return queryset


def model_with_annotation(model: type[models.Model], key: str, value: Optional[str] = None) -> QuerySet:
    """
    Return every resource of a model that has an annotation, and optionally a particular value.

    :param model: The model, e.g. ``LLMClient``.
    :param key: The annotation key.
    :param value: The value to match, or ``None`` for any value.
    :returns: The resources, not restricted by any user's permissions.
    :raises SmarterAnnotationError: If the key is invalid.
    """
    operator: AnnotationOperator = "equals"
    if value is None:
        operator = "exists"
    requirement = AnnotationRequirement(key=validate_annotation_key(key), operator=operator, value=value)
    resources = filter_by_annotations(model._default_manager.all(), [requirement])  # pylint: disable=W0212
    return resources


__all__ = [
    "AnnotationSelector",
    "QuerySetType",
    "filter_by_annotations",
    "model_with_annotation",
    "parse_annotation_requirement",
    "parse_annotation_selector",
]
