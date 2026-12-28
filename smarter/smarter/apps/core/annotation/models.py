"""
The Annotation model, its queries, and the functions that read the annotations of resources.

An annotation is a pair of key and value that connects a Smarter resource to a record in another system. Each is stored
as one row, so that Smarter can find every resource, of any kind, that has a particular annotation.

**What it provides**

- :class:`Annotation`, the row.
- :class:`AnnotationQuerySet`, the queries: search the annotations with :meth:`~AnnotationQuerySet.with_key` and
  :meth:`~AnnotationQuerySet.with_prefix`, and write a resource's annotations with :meth:`~AnnotationQuerySet.sync`.
- :func:`get_cached_annotations`, which reads one resource's annotations from the cache, and
  :func:`prefetch_annotations`, which reads those of a whole list at once.
- :func:`annotation_root_model` and :func:`annotation_content_type`, which determine how a row identifies its resource.

**How a row identifies its resource**

:class:`smarter.apps.core.platform.models.MetaDataModel`, to whose subclasses annotations belong, is abstract, so a
foreign key can't refer to it. A row uses Django's content types framework instead, as django-taggit's tags do:
``content_type`` is the resource's model, and ``object_id`` its primary key.

A resource that uses multi-table inheritance is stored under its root model. For example, the annotations of a
``PluginMetaStatic`` are stored under ``PluginMeta``, the table that holds its metadata, so that both classes read the
same annotations.

**How it works**

When an LLMClient is saved with new annotations, ``MetaDataModel`` calls :meth:`AnnotationManager.sync` with the
complete map. ``sync()`` compares it with the stored rows, creates, updates and deletes rows until they match, and
reports the changes to :func:`smarter.apps.core.annotation.handlers.dispatch_annotation_changes`. The receivers in
:mod:`smarter.apps.core.annotation.receivers` invalidate the cached annotations.
"""

from collections.abc import Iterable
from typing import Optional, Union

from cache_results import cache_results
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models, transaction
from django.db.models.functions import Cast
from django.db.models.query import QuerySet

from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.models.timestamped_model import TimestampedModel

from .const import ANNOTATION_KEY_MAX_LENGTH, ANNOTATION_KEY_PREFIX_MAX_LENGTH
from .contract import AnnotationChange
from .validation import AnnotationsMap, split_annotation_key

logger = logging.getSmarterLogger(__name__)

ModelOrInstance = Union[type[models.Model], models.Model]
"""A Django model class, or one of its instances."""


def annotation_root_model(model: ModelOrInstance) -> type[models.Model]:
    """
    Return the model under which a resource's annotations are stored.

    That is the resource's farthest concrete ancestor: the model itself, unless it uses
    multi-table inheritance. Proxy models resolve to their concrete model.

    :param model: A model class or instance.
    :returns: The root model.
    :raises TypeError: if ``model`` has no concrete model.
    """
    # pylint: disable=W0212
    concrete = model._meta.concrete_model
    if concrete is None:
        raise TypeError(f"{model} is not a concrete Django model.")
    parents = concrete._meta.get_parent_list()
    if not parents:
        return concrete
    root = parents[-1]
    return root


def annotation_content_type(model: ModelOrInstance) -> ContentType:
    """
    Return the content type under which a resource's annotations are stored.

    :param model: A model class or instance.
    :returns: The content type of :func:`annotation_root_model`.
    """
    root_model = annotation_root_model(model)
    content_type = ContentType.objects.get_for_model(root_model)
    return content_type


@cache_results(timeout=smarter_settings.subsystem_cache_expiration)
def get_cached_annotations(content_type_id: int, pk: str) -> AnnotationsMap:
    """
    Return the annotations of one resource, from the cache when possible.

    The cached value is invalidated, once the transaction commits, whenever one of the resource's rows is saved or
    deleted, whether by :meth:`AnnotationQuerySet.sync`, in the Django admin, or directly. See
    :mod:`smarter.apps.core.annotation.receivers`.

    :param content_type_id: The id of the resource's content type, from :func:`annotation_content_type`.
    :param pk: The resource's primary key, as a string.
    :returns: The annotations, in the order in which they were added.
    """
    rows = Annotation.objects.filter(content_type_id=content_type_id, object_id=pk).order_by("id")
    return {row.key: row.value for row in rows}


def prefetch_annotations(instances: Iterable[models.Model]) -> None:
    """
    Read the annotations of many resources at once, in one query per kind.

    It is the equivalent of ``prefetch_related()``, which doesn't work for annotations, because they aren't a Django
    relation. Call it with a page of resources before showing their annotations, so that the page doesn't cost one query
    per resource. The annotations are kept on each instance, where
    :attr:`smarter.apps.core.platform.models.MetaDataModel.annotations` returns them until they are next assigned or
    saved. Instances that can't have annotations, or have no primary key, are skipped.

    **Example:**

    .. code-block:: python

        page = list(LLMClient.objects.filter(user_profile=user_profile)[:50])
        prefetch_annotations(page)
        [llmclient.annotations for llmclient in page]  # no more queries

    :param instances: The resources, of one kind or several.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.core.platform.models import MetaDataModel

    by_content_type: dict[int, dict[str, list[MetaDataModel]]] = {}
    for instance in instances:
        if not isinstance(instance, MetaDataModel) or instance.pk is None:
            continue
        content_type_id = annotation_content_type(instance).pk
        by_pk = by_content_type.setdefault(content_type_id, {})
        instances_with_pk = by_pk.setdefault(str(instance.pk), [])
        instances_with_pk.append(instance)
    for content_type_id, by_pk in by_content_type.items():
        found: dict[str, AnnotationsMap] = {pk: {} for pk in by_pk}
        rows = Annotation.objects.filter(content_type_id=content_type_id, object_id__in=list(by_pk)).order_by("id")
        for object_id, key, value in rows.values_list("object_id", "key", "value"):
            found[object_id][key] = value
        for pk, annotations in found.items():
            for instance in by_pk[pk]:
                instance._prefetched_annotations = dict(annotations)  # pylint: disable=protected-access


class AnnotationQuerySet(QuerySet["Annotation"]):
    """
    A query for annotations, with methods for the questions that integrations ask of them.

    An integration usually starts with a record in its own system, and needs the matching resources in Smarter. For
    example, "which resources did we build for customer A-10042?" is answered with::

        Annotation.objects.with_key("acme.com/crm-account-id", "A-10042").resources()

    **Methods to start with**

    - **To search**: :meth:`with_key` finds the annotations with a key, and :meth:`with_prefix` all of those that an
      integration owns. :meth:`for_model` limits them to one kind of resource, and :meth:`for_object` to a single
      resource.
    - **To find the resources**: :meth:`resources` returns them, whatever their kind. :meth:`object_ids_for` returns
      their primary keys, for use in another query.
    - **To write**: :meth:`sync` replaces a resource's annotations, and :meth:`delete_for_object` deletes them.

    The search methods return another ``AnnotationQuerySet``, so they can be chained in any order.

    The results are not restricted to what a user may see. A caller that shows them to a user must apply that
    restriction, or filter a permitted queryset with
    :func:`smarter.apps.core.annotation.selectors.filter_by_annotations` instead.

    Only :meth:`sync` and :meth:`delete_for_object` report changes to the annotation handlers. Django's own ``update()``
    reports nothing, and leaves the cached annotations out of date.
    """

    def for_model(self, model: ModelOrInstance) -> "AnnotationQuerySet":
        """
        Return the annotations of every resource of a model, e.g. every LLMClient.

        :param model: A model class or instance.
        :returns: The annotations.
        """
        return self.filter(content_type=annotation_content_type(model))

    def for_object(self, instance: models.Model) -> "AnnotationQuerySet":
        """
        Return the annotations of one resource.

        :param instance: The resource.
        :returns: The annotations.
        """
        return self.filter(content_type=annotation_content_type(instance), object_id=str(instance.pk))

    def with_key(self, key: str, value: Optional[str] = None) -> "AnnotationQuerySet":
        """
        Return the annotations with a key, and optionally a value.

        :param key: The annotation key, e.g. ``acme.com/crm-account-id``.
        :param value: The value to match exactly, or ``None`` for any value.
        :returns: The annotations.
        """
        queryset = self.filter(key=key)
        if value is not None:
            queryset = queryset.filter(value=value)
        return queryset

    def with_prefix(self, prefix: str) -> "AnnotationQuerySet":
        """
        Return the annotations whose key's prefix is ``prefix``, or one of its subdomains.

        :param prefix: A DNS domain, e.g. ``acme.com``.
        :returns: The annotations.
        """
        return self.filter(models.Q(prefix=prefix) | models.Q(prefix__endswith="." + prefix))

    def object_ids_for(self, model: ModelOrInstance) -> QuerySet:
        """
        Return the ``object_id`` of each annotation, as the primary key type of ``model``, for a subquery.

        ``object_id`` is a string, because some resources' primary keys are. Casting it back to an
        integer key lets the database compare it with the resource table's index.

        **Example:**

        .. code-block:: python

            LLMClient.objects.filter(pk__in=Annotation.objects.with_key("acme.com/id").object_ids_for(LLMClient))

        :param model: The resources' model.
        :returns: A single-column queryset of primary keys.
        """
        pk_field = annotation_root_model(model)._meta.pk  # pylint: disable=W0212
        if isinstance(pk_field, (models.AutoField, models.BigAutoField, models.IntegerField)):
            return self.annotate(resource_pk=Cast("object_id", models.BigIntegerField())).values("resource_pk")
        return self.values("object_id")

    def resources(self) -> list[models.Model]:
        """
        Return the resources, of any kind, that these annotations belong to.

        This is the lookup from a key in another system to the Smarter resources that are associated
        with it, e.g. every resource annotated ``acme.com/crm-account-id=A-10042``. Resources are
        returned as their root model (see :func:`annotation_root_model`), and are not filtered by
        any user's permissions.

        **Example:**

        .. code-block:: python

            Annotation.objects.with_key("acme.com/crm-account-id", "A-10042").resources()

        :returns: The resources, ordered by kind, then primary key.
        """
        ids_by_content_type: dict[int, set[str]] = {}
        for content_type_id, object_id in self.values_list("content_type_id", "object_id"):
            ids_by_content_type.setdefault(content_type_id, set()).add(object_id)
        retval: list[models.Model] = []
        for content_type_id in sorted(ids_by_content_type):
            model = ContentType.objects.get_for_id(content_type_id).model_class()
            if model is None:
                continue
            # pylint: disable=W0212
            retval.extend(model._default_manager.filter(pk__in=ids_by_content_type[content_type_id]).order_by("pk"))
        return retval

    def sync(self, instance: models.Model, annotations: AnnotationsMap) -> list[AnnotationChange]:
        """
        Replace a resource's annotations, and return what changed.

        A key that isn't in ``annotations`` is removed, as when a manifest no longer contains it. Annotations that stay
        the same are not written. Once the transaction commits, the changes are reported to the ``annotations_changed``
        signal and to the annotation handlers.

        :param instance: The resource, already saved.
        :param annotations: The complete annotations of the resource, already validated.
        :returns: The changes, in the order of their keys.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.models import MetaDataModel

        from .handlers import dispatch_annotation_changes

        content_type = annotation_content_type(instance)
        # annotations read by prefetch_annotations() are about to be out of date.
        # only a MetaDataModel has them: prefetch_annotations() skips every other model.
        if isinstance(instance, MetaDataModel):
            instance._prefetched_annotations = None  # pylint: disable=protected-access
        with transaction.atomic():
            existing = {
                row.key: row
                for row in self.select_for_update().filter(content_type=content_type, object_id=str(instance.pk))
            }
            changes: list[AnnotationChange] = []
            for key in sorted(set(existing) | set(annotations)):
                row = existing.get(key)
                new_value = annotations.get(key)
                if row is None:
                    # the key is new.
                    if new_value is not None:
                        self.create(content_type=content_type, object_id=str(instance.pk), key=key, value=new_value)
                        changes.append(AnnotationChange(key=key, old_value=None, new_value=new_value))
                elif new_value is None:
                    # the key was removed.
                    row.delete()
                    changes.append(AnnotationChange(key=key, old_value=row.value, new_value=None))
                elif row.value != new_value:
                    # the key's value changed.
                    changes.append(AnnotationChange(key=key, old_value=row.value, new_value=new_value))
                    row.value = new_value
                    row.save(update_fields=["value", "updated_at"])
        if changes:
            logger.debug(
                "%s changes to the annotations of %s %s",
                len(changes),
                content_type.model,
                instance.pk,
            )
            dispatch_annotation_changes(instance, changes)
        return changes

    def delete_for_object(self, instance: models.Model) -> list[AnnotationChange]:
        """
        Delete a resource's annotations, because the resource itself is deleted.

        Once the transaction commits, the removals are reported to the ``annotations_changed`` signal and to the
        annotation handlers, with ``resource_deleted=True``.

        :param instance: The resource that is being deleted.
        :returns: The removals, in the order of their keys.
        """
        # pylint: disable=import-outside-toplevel
        from .handlers import dispatch_annotation_changes

        content_type = annotation_content_type(instance)
        rows = list(self.filter(content_type=content_type, object_id=str(instance.pk)).order_by("key"))
        if not rows:
            return []
        self.filter(pk__in=[row.pk for row in rows]).delete()
        changes = [AnnotationChange(key=row.key, old_value=row.value, new_value=None) for row in rows]
        dispatch_annotation_changes(instance, changes, resource_deleted=True)
        return changes


class AnnotationManager(models.Manager["Annotation"]):
    """
    The manager behind ``Annotation.objects``, the starting point of every query for annotations.

    It offers the methods of :class:`AnnotationQuerySet` directly, such as
    ``Annotation.objects.with_key("acme.com/crm-account-id")``. Each method starts a new :class:`AnnotationQuerySet`,
    and calls its method of the same name, where the behavior is described.

    Django can generate such a manager from a queryset, but type checkers don't recognize the generated methods, so they
    are declared here. A new method of :class:`AnnotationQuerySet` must be added here too before ``Annotation.objects``
    has it. ``resources()`` and ``object_ids_for()`` are deliberately absent, because they only make sense for a
    filtered query.
    """

    def get_queryset(self) -> AnnotationQuerySet:
        """Return an AnnotationQuerySet of every annotation."""
        return AnnotationQuerySet(self.model, using=self._db)

    def all(self) -> AnnotationQuerySet:
        """Return every annotation."""
        return self.get_queryset()

    def filter(self, *args, **kwargs) -> AnnotationQuerySet:
        """
        Return the annotations that match the filter.

        :param args: ``Q`` objects, as for :meth:`django.db.models.query.QuerySet.filter`.
        :param kwargs: Field lookups, as for :meth:`django.db.models.query.QuerySet.filter`.
        :returns: The annotations.
        """
        return self.get_queryset().filter(*args, **kwargs)

    def exclude(self, *args, **kwargs) -> AnnotationQuerySet:
        """
        Return the annotations that don't match the filter.

        :param args: ``Q`` objects, as for :meth:`django.db.models.query.QuerySet.exclude`.
        :param kwargs: Field lookups, as for :meth:`django.db.models.query.QuerySet.exclude`.
        :returns: The annotations.
        """
        return self.get_queryset().exclude(*args, **kwargs)

    def none(self) -> AnnotationQuerySet:
        """Return no annotations."""
        return self.get_queryset().none()

    def for_model(self, model: ModelOrInstance) -> AnnotationQuerySet:
        """
        Return the annotations of every resource of a model; see :meth:`AnnotationQuerySet.for_model`.

        :param model: A model class or instance.
        :returns: The annotations.
        """
        return self.get_queryset().for_model(model)

    def for_object(self, instance: models.Model) -> AnnotationQuerySet:
        """
        Return the annotations of one resource; see :meth:`AnnotationQuerySet.for_object`.

        :param instance: The resource.
        :returns: The annotations.
        """
        return self.get_queryset().for_object(instance)

    def with_key(self, key: str, value: Optional[str] = None) -> AnnotationQuerySet:
        """
        Return the annotations with a key, and optionally a value; see :meth:`AnnotationQuerySet.with_key`.

        :param key: The annotation key, e.g. ``acme.com/crm-account-id``.
        :param value: The value to match exactly, or ``None`` for any value.
        :returns: The annotations.
        """
        return self.get_queryset().with_key(key, value)

    def with_prefix(self, prefix: str) -> AnnotationQuerySet:
        """
        Return the annotations whose key's prefix is ``prefix``; see :meth:`AnnotationQuerySet.with_prefix`.

        :param prefix: A DNS domain, e.g. ``acme.com``.
        :returns: The annotations.
        """
        return self.get_queryset().with_prefix(prefix)

    def sync(self, instance: models.Model, annotations: AnnotationsMap) -> list[AnnotationChange]:
        """
        Make a resource's annotations exactly ``annotations``; see :meth:`AnnotationQuerySet.sync`.

        :param instance: The resource, already saved.
        :param annotations: The resource's annotations, already validated.
        :returns: The changes, in key order.
        """
        return self.get_queryset().sync(instance, annotations)

    def delete_for_object(self, instance: models.Model) -> list[AnnotationChange]:
        """
        Delete a resource's annotations; see :meth:`AnnotationQuerySet.delete_for_object`.

        :param instance: The resource being deleted.
        :returns: The removals.
        """
        return self.get_queryset().delete_for_object(instance)


class Annotation(TimestampedModel):
    """
    A note that other software attaches to a Smarter resource: one key, and one value.

    Organizations rarely use Smarter alone, and their other systems need to connect their own records to its
    resources. An annotation stores such a connection on the resource itself, so that nobody has to add a column to
    Smarter, or keep a table of matching ids elsewhere. In practice, an annotation might record:

    - the customer in a CRM system for whom an LLMClient was built: ``acme.com/crm-account-id: A-10042``;
    - the cost center that a finance department charges for a resource;
    - the ticket in which a change was requested and approved;
    - the id of the course, in a university's learning management system, to which a class section corresponds.

    **How annotations differ from tags**

    A tag is a word that helps people to find resources, such as ``biology``. An annotation is a pair of key and
    value, written for a program to read. Annotations follow those of Kubernetes: the key begins with a domain name
    that identifies the software that owns it, such as ``acme.com``, so that two integrations never overwrite each
    other's. Smarter stores the value, and leaves its meaning to the owner.

    **Working with annotations**

    Users write them under ``metadata.annotations`` in a manifest. In Python, read and write the annotations of one
    resource through :attr:`smarter.apps.core.platform.models.MetaDataModel.annotations`, which validates them. Use
    this model directly to search the annotations of many resources.

    **Fields**

    - ``content_type`` and ``object_id``: the annotated resource, which can be of any model. ``object_id`` is a
      string, because some resources have string keys. ``content_object`` returns the resource itself.
    - ``key``: an optional prefix, a slash and a name. A resource has at most one annotation with each key.
    - ``prefix``: the prefix of the key, e.g. ``acme.com``, or empty. :meth:`save` sets it from the key, so that every
      annotation of one integration can be found quickly.
    - ``value``: a string.

    **Example**

    .. code-block:: python

        from smarter.apps.core.annotation.models import Annotation

        # every Smarter resource of any kind that maps to CRM account A-10042
        Annotation.objects.with_key("acme.com/crm-account-id", "A-10042").resources()

        # every annotation that acme.com's integration owns
        Annotation.objects.with_prefix("acme.com")
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        verbose_name = "Annotation"
        verbose_name_plural = "Annotations"
        constraints = [
            models.UniqueConstraint(
                fields=["content_type", "object_id", "key"], name="annotation_unique_key_per_resource"
            ),
        ]
        indexes = [
            models.Index(fields=["content_type", "object_id"], name="annotation_resource_idx"),
            models.Index(fields=["key", "content_type"], name="annotation_key_idx"),
            models.Index(fields=["prefix"], name="annotation_prefix_idx"),
        ]

    objects: AnnotationManager = AnnotationManager()

    content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
        related_name="+",
        help_text="The kind of the annotated resource: its root model.",
    )
    object_id = models.CharField(
        max_length=255,
        help_text="The primary key of the annotated resource, as a string: some resources' keys are strings.",
    )
    content_object = GenericForeignKey("content_type", "object_id")
    key = models.CharField(
        max_length=ANNOTATION_KEY_MAX_LENGTH,
        help_text="The annotation key, e.g. 'acme.com/crm-account-id': an optional DNS prefix, then a name.",
    )
    prefix = models.CharField(
        max_length=ANNOTATION_KEY_PREFIX_MAX_LENGTH,
        blank=True,
        default="",
        help_text="The key's prefix, e.g. 'acme.com', or empty when the key has none. Set from the key.",
    )
    value = models.TextField(blank=True, default="", help_text="The annotation value, a string.")

    def save(self, *args, **kwargs) -> None:
        """
        Set the prefix from the key, then save.

        When ``update_fields`` is given, ``prefix`` is added to it, so that the prefix is saved too.

        :param args: Passed to Django's ``save()``.
        :param kwargs: Passed to Django's ``save()``.
        """
        prefix, _name = split_annotation_key(self.key)
        if prefix is None:
            prefix = ""
        self.prefix = prefix
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "prefix" not in update_fields:
            kwargs["update_fields"] = [*update_fields, "prefix"]
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        """
        Return the annotation's key and value.

        :returns: The text, in the format ``<key>=<value>``.
        """
        return f"{self.key}={self.value}"


__all__ = [
    "Annotation",
    "AnnotationManager",
    "AnnotationQuerySet",
    "annotation_content_type",
    "annotation_root_model",
    "get_cached_annotations",
    "prefetch_annotations",
]
