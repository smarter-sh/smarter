"""
The Pydantic models with which the Annotation app describes a change to an annotation, and a search for annotations.

An annotation connects a Smarter resource to a record in another system, e.g. ``acme.com/crm-account-id: A-10042``. The
software that owns the annotation has two needs: to learn when the connection changes, and to find the resources that
are connected to a record. There is one model for each:

- :class:`AnnotationChange` states that one annotation was added, changed or removed, and its value before and after.
  :meth:`~smarter.apps.core.annotation.models.AnnotationQuerySet.sync` creates one for each difference when a resource
  is saved. Annotation handlers and the ``annotations_changed`` signal receive it.
- :class:`AnnotationRequirement` is one condition of a search. A user writes ``acme.com/crm-account-id=A-10042``, and
  :func:`~smarter.apps.core.annotation.selectors.parse_annotation_requirement` turns it into a key, an operator and a
  value, which :func:`~smarter.apps.core.annotation.selectors.filter_by_annotations` applies to a query.

Both are immutable, so they can be passed to several functions without one affecting another.
"""

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from .validation import split_annotation_key

AnnotationAction = Literal["added", "changed", "removed"]
"""What happened to an annotation: it is new, its value differs, or it no longer exists."""

AnnotationOperator = Literal["exists", "not_exists", "equals", "not_equals"]
"""The test that an :class:`AnnotationRequirement` applies to a resource's annotation."""


class AnnotationChange(BaseModel):
    """
    A change to one annotation of a resource: its key, and its value before and after.

    Annotations connect a resource to a record in another system, so that system often needs to know when they change.
    For example, when a user applies a manifest that moves an LLMClient from one customer to another, the change says
    that ``acme.com/crm-account-id`` was ``A-10042`` and is now ``A-20017``. An integration can then update both
    customers' records.

    Smarter creates one ``AnnotationChange`` for each annotation that differs when a resource is saved, and for each
    annotation of a resource that is deleted. Annotation handlers receive it in their ``AnnotationEvent``, and receivers
    of the ``annotations_changed`` signal receive a list. An annotation whose value stays the same produces no change.

    **Fields**

    - ``key``: the key of the annotation, e.g. ``acme.com/crm-account-id``.
    - ``old_value``: the previous value, or null if the annotation was added.
    - ``new_value``: the new value, or null if the annotation was removed. An empty string is a value like any other.

    ``action`` summarizes the two values as ``added``, ``changed`` or ``removed``. The model is immutable, because every
    handler receives the same object.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str = Field(..., description="The annotation key, e.g. 'acme.com/crm-account-id'.")
    old_value: Optional[str] = Field(default=None, description="The value before the change, or None if it was added.")
    new_value: Optional[str] = Field(default=None, description="The value after the change, or None if it was removed.")

    @property
    def action(self) -> AnnotationAction:
        """
        What happened to the annotation, derived from its two values.

        :returns: ``added``, ``changed`` or ``removed``.
        """
        if self.old_value is None:
            return "added"
        if self.new_value is None:
            return "removed"
        return "changed"

    @property
    def prefix(self) -> Optional[str]:
        """
        The part of the key before its first slash, which identifies the software that owns the annotation.

        :returns: The prefix, e.g. ``acme.com``, or None if the key has none.
        """
        return split_annotation_key(self.key)[0]


class AnnotationRequirement(BaseModel):
    """
    One condition for finding resources by their annotations, such as "belongs to CRM customer A-10042".

    Users write a requirement as text, in the syntax of Kubernetes label selectors. The text can be the ``annotation``
    query parameter of the CLI's ``get`` API, or a search in the web console. Smarter parses it into an
    ``AnnotationRequirement``, and returns the resources that meet it. A search with several requirements returns the
    resources that meet all of them.

    ============================  ============  ====================================================
    Requirement                   Operator      Matches the resources whose annotation
    ============================  ============  ====================================================
    ``acme.com/crm-id``           exists        ``acme.com/crm-id`` exists, with any value
    ``!acme.com/crm-id``          not_exists    ``acme.com/crm-id`` doesn't exist
    ``acme.com/crm-id=A-10042``   equals        ``acme.com/crm-id`` is ``A-10042``
    ``acme.com/crm-id!=A-10042``  not_equals    ``acme.com/crm-id`` is missing, or isn't ``A-10042``
    ============================  ============  ====================================================

    As in Kubernetes, ``not_equals`` also matches the resources that don't have the annotation at all.

    **Fields**

    - ``key``: the key of the annotation to test.
    - ``operator``: the test, one of those in the table.
    - ``value``: the value to compare with, exactly. It is null for ``exists`` and ``not_exists``.

    ``str(requirement)`` returns the text again.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str = Field(..., description="The annotation key.")
    operator: AnnotationOperator = Field(..., description="How the annotation is tested.")
    value: Optional[str] = Field(default=None, description="The value, for 'equals' and 'not_equals'.")

    def __str__(self) -> str:
        """
        Return the requirement in the syntax of an annotation selector.

        :returns: ``key``, ``!key``, ``key=value`` or ``key!=value``, depending on the operator.
        """
        if self.operator == "exists":
            return self.key
        if self.operator == "not_exists":
            return "!" + self.key
        if self.operator == "equals":
            return f"{self.key}={self.value}"
        return f"{self.key}!={self.value}"


__all__ = ["AnnotationAction", "AnnotationChange", "AnnotationOperator", "AnnotationRequirement"]
