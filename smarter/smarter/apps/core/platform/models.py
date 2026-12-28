"""
The base class of everything on Smarter that people give a name to, such as an LLMClient, a budget or an account.

Whatever a resource does, a person needs to find it, know what it is for, and organize it with others. The ``metadata``
section at the top of every manifest has the answers: a name, a description, a version, tags and annotations.
:class:`MetaDataModel` stores that section, so every kind of resource has it in the same form.

Because so much refers to a resource by its name, the class also looks rows up by name in the cache, and keeps the
cache correct when a row is renamed.

**Where the rest is**

- A resource that belongs to a user extends :class:`~smarter.apps.core.account.models.MetaDataWithOwnershipModel`, which
  adds the owner to this class.
- The rows of the annotations are in :mod:`smarter.apps.core.annotation`.
- The timestamps and the cached lookup by primary key come from :mod:`smarter.lib.django.models.timestamped_model`.
"""

from collections.abc import Collection
from functools import cached_property
from typing import Any, Optional, Self

from cache_results import CachedFunction, cache_results
from django.apps import apps
from django.db import models
from django.db.models.query import QuerySet
from taggit.managers import TaggableManager

from smarter.apps.core.annotation.validation import (
    AnnotationsInput,
    AnnotationsMap,
    normalize_annotations,
)
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterValueError
from smarter.common.utils import rfc1034_compliant_str
from smarter.lib import logging
from smarter.lib.django.models.timestamped_model import (
    TimestampedModel,
    should_log_verbose,
)
from smarter.lib.django.validators import SmarterValidator

logger = logging.getSmarterLogger(__name__)
cache_prefix = f"{__name__}."


verbose_logger = logging.WaffleSwitchedLoggerWrapper(logger, should_log_verbose)


@cache_results(timeout=smarter_settings.subsystem_cache_expiration)
def _get_tags_by_model_and_pk(model_label: str, pk: int) -> list[str]:
    """
    Return the tag names of a MetaDataModel instance, cached for ``smarter_settings.subsystem_cache_expiration``.

    :func:`smarter.apps.core.platform.receivers.tags_changed` invalidates it.

    :param model_label: The model's label, e.g. ``llmclient.LLMClient``.
    :param pk: The instance's primary key.
    :returns: The names of the instance's tags.
    """
    model = apps.get_model(model_label)
    instance = model.objects.get(pk=pk)
    retval = [tag.name for tag in instance.tags.all()]
    verbose_logger.debug(
        "fetched and cached tags for %s with pk=%s from database",
        model_label,
        pk,
    )
    return retval


class MetaDataModel(TimestampedModel):
    """
    The abstract base of everything on Smarter that has a name: its label, as on the spine of a binder.

    MetaDataModel is a precursor and base class of the SAM manifest.

    People need to recognize, find and organize the things that they create, whatever those things do. An LLMClient, a
    budget and an account have little in common, but each has a name, a description of what it is for, a version, and
    tags. This class defines these once, so that they look and behave the same everywhere.

    They are the ``metadata`` section with which every Smarter manifest begins:

    .. code-block:: yaml

        apiVersion: smarter.sh/v1
        kind: LLMClient
        metadata:
          name: homework_helper
          description: Answers the questions of Biology 101's students.
          version: 1.0.0
          tags:
            - biology
          annotations:
            example.edu/course-id: BIO-101

    **Which base class to extend**

    - :class:`~smarter.apps.core.account.models.MetaDataWithOwnershipModel`, which extends this one, for a resource
      that a user creates and owns. Almost every model needs this.
    - ``MetaDataModel`` for something that has a name but no owner: an Account, a UserProfile and a Budget.
    - ``TimestampedModel`` for a row that people never name, such as a charge.

    **Fields**

    - ``name``: the name, in snake_case, by which manifests and commands refer to the thing. Whether it is unique is
      up to the model.
    - ``description``: a sentence or two for other people.
    - ``version``: a semantic version, e.g. ``1.0.0``. Whoever maintains the resource decides when to change it.
    - ``tags``: words by which to find and group resources. Read :attr:`tags_list` for a list of strings.
    - :attr:`annotations`: pairs of key and value for other software. They look like a field, but are rows of
      :class:`~smarter.apps.core.annotation.models.Annotation`. Assigning to them takes effect with the next
      :meth:`save`.

    ``created_at`` and ``updated_at`` come from ``TimestampedModel``.

    **Methods to start with**

    - :meth:`get_cached_object` finds a row by its name or primary key, from the cache.
    - :meth:`with_annotation` finds the rows that have an annotation.
    - :meth:`rename` and :meth:`clone` validate and save the result.

    The class is abstract, and has no table of its own.
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        abstract = True

    name = models.CharField(
        max_length=255,
        help_text="Name in camelCase, e.g., 'apiKey', no special characters.",
        validators=[SmarterValidator.validate_snake_case, SmarterValidator.validate_no_spaces],
    )
    description = models.TextField(
        help_text="A brief description of this resource. Be verbose, but not too verbose.",
        blank=True,
        null=True,
        default="",
    )
    version = models.CharField(
        max_length=255,
        default="1.0.0",
        help_text="Semantic version in the format MAJOR.MINOR.PATCH, e.g., '1.0.0'.",
        blank=True,
        null=True,
    )
    tags = TaggableManager(
        blank=True,
        help_text="Tags for categorizing and organizing this resource.",
    )

    _pending_annotations: Optional[AnnotationsMap] = None
    """Annotations assigned to the instance, and written to the database by the next ``save()``."""

    _prefetched_annotations: Optional[AnnotationsMap] = None
    """Annotations that :func:`~smarter.apps.core.annotation.models.prefetch_annotations` read for a whole list."""

    _loaded_name: Optional[str] = None
    """The name the row had when it was loaded or last saved, so that :meth:`save` can invalidate it after a rename."""

    @property
    def annotations(self) -> AnnotationsMap:
        """
        The resource's annotations: a map of string keys to string values, as in Kubernetes.

        Assigning to it validates the new annotations, and the next ``save()`` makes the stored
        annotations exactly these, adding, changing and removing rows of
        :class:`smarter.apps.core.annotation.models.Annotation`. Assignment accepts a map, or the list of
        one-key maps of older manifests, and converts scalar values to strings.

        **Example:**

        .. code-block:: python

            llmclient.annotations = {**llmclient.annotations, "acme.com/crm-account-id": "A-10042"}
            llmclient.save()

        :returns: A copy of the annotations. Changing it doesn't change the resource.
        """
        if self._pending_annotations is not None:
            return dict(self._pending_annotations)
        if self._prefetched_annotations is not None:
            return dict(self._prefetched_annotations)
        if self.pk is None:
            return {}
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.annotation.models import (
            annotation_content_type,
            get_cached_annotations,
        )

        return dict(get_cached_annotations(annotation_content_type(self).pk, str(self.pk)))

    @annotations.setter
    def annotations(self, value: AnnotationsInput) -> None:
        """
        Validate the annotations, and keep them for the next ``save()``.

        :param value: The annotations, which replace all existing ones.
        :raises SmarterAnnotationError: If a key or value is invalid.
        """
        self._pending_annotations = normalize_annotations(value)
        self._prefetched_annotations = None

    def set_annotation(self, key: str, value: object) -> None:
        """
        Add or change one annotation of a saved resource, immediately.

        :param key: The annotation key, e.g. ``acme.com/crm-account-id``.
        :param value: The value. Scalars are converted to strings.
        :raises SmarterAnnotationError: If the key or value is invalid.
        """
        self.annotations = {**self.annotations, key: value}
        self.save_annotations()

    def remove_annotation(self, key: str) -> None:
        """
        Remove one annotation of a saved resource, immediately.

        Does nothing if it doesn't exist.

        :param key: The annotation key.
        """
        annotations = self.annotations
        if key in annotations:
            annotations.pop(key)
            self.annotations = annotations
            self.save_annotations()

    def save_annotations(self) -> None:
        """
        Write the annotations assigned since the last ``save()`` to the database.

        The resource's other fields are not saved. Nothing happens if no annotations were assigned, or if the resource
        itself has not been saved yet.
        """
        if self._pending_annotations is None or self.pk is None:
            return
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.annotation.models import Annotation

        pending = self._pending_annotations
        self._pending_annotations = None
        Annotation.objects.sync(self, pending)

    @classmethod
    def with_annotation(cls, key: str, value: Optional[str] = None) -> QuerySet:
        """
        Return the resources of this model that have the annotation ``key``, with ``value`` if given.

        **Example:**

        .. code-block:: python

            LLMClient.with_annotation("acme.com/crm-account-id", "A-10042")

        :param key: The annotation key.
        :param value: The value to match, or ``None`` for any value.
        :returns: The resources, not filtered by any user's permissions.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.annotation.selectors import model_with_annotation

        return model_with_annotation(cls, key, value)

    def validate(self):
        """
        Validate the model: its version, when set, must be a semantic version.

        :raises SmarterValueError: if the version is not ``MAJOR.MINOR.PATCH``.
        """
        super().validate()
        # version should be a semantic version: MAJOR.MINOR.PATCH
        if self.version and not SmarterValidator.is_valid_semantic_version(self.version):
            raise SmarterValueError(f"Version '{self.version}' is not a valid semantic version (MAJOR.MINOR.PATCH).")

    def clone(self, new_name: str, new_version: Optional[str] = None) -> "MetaDataModel":
        """
        Clone the model instance with a new name and optional new version.

        Only the name, version, description and annotations are copied. The clone is validated
        and saved.

        :param new_name: The name for the cloned instance.
        :param new_version: The version for the cloned instance. If not provided, it will be the same as the original.
        :returns: The new, saved instance.
        """
        clone_kwargs = {
            "name": new_name,
            "version": new_version if new_version is not None else self.version,
            "description": self.description,
            "annotations": self.annotations,
        }
        clone_instance = self.__class__(**clone_kwargs)
        clone_instance.full_clean()  # Validate the cloned instance
        clone_instance.save()  # Save the new instance to the database
        return clone_instance

    def rename(self, new_name: str) -> "MetaDataModel":
        """
        Rename the model instance with a new name.

        The instance is validated and saved.

        :param new_name: The new name for the instance.
        :returns: The updated instance of MetaDataModel with the new name.
        """
        self.name = new_name
        self.full_clean()  # Validate the updated instance
        self.save()  # Save the changes to the database
        return self

    @cached_property
    def ready(self) -> bool:
        """
        Return whether the instance is ready for use: the base class says so, and it has a name.

        :returns: True if the instance is ready.
        """
        return super().ready and self.name is not None

    @cached_property
    def rfc1034_compliant_name(self) -> Optional[str]:
        """
        Return the resource's name in a form that is valid in a URL and in a DNS label, as RFC 1034 defines it.

        **Example:**

        .. code-block:: python

            self.name = 'Example LLMClient 1'
            self.rfc1034_compliant_name  # 'example-llmclient-1'

        :returns: The converted name, or None if ``self.name`` is not set.
        """
        if self.name:
            return rfc1034_compliant_str(self.name)
        return None

    @cached_property
    def tags_list(self) -> list[str]:
        """
        Return the tags as a list of strings.

        It is cached twice: ``cached_property`` keeps it on the instance, which is the fastest
        lookup, and ``cache_results`` keeps it in the Django cache, which outlives the instance.

        :returns: List of tag names.
        """
        return _get_tags_by_model_and_pk(self._meta.label, self.pk)

    def invalidate_tags_list(self) -> None:
        """Drop the cached value of :attr:`tags_list`, after the tags change."""
        _get_tags_by_model_and_pk.invalidate(self._meta.label, self.pk)

    @classmethod
    def _cached_by_name(cls) -> CachedFunction[..., "MetaDataModel"]:
        """
        Return the cached function that finds a row by its name alone.

        The cache key is built from the function's qualified name and its arguments, so the function that one call
        returns reads and invalidates the entries of the one that another call returned.

        :returns: The function, whose arguments are the name and the model's class name.
        """

        @cache_results(timeout=cls.cache_expiration)
        def _get_object_by_name(name: str, class_name: str = cls.__name__) -> "MetaDataModel":
            """
            Read a row from the database, with its tags.

            The result is cached.

            :param name: The row's name.
            :param class_name: The class's name, which is part of the cache key.
            :returns: The row.
            :raises DoesNotExist: If no row has the name.
            :raises MultipleObjectsReturned: If several rows have it. Neither error is cached.
            """
            try:
                # taggit has no type information, so django-stubs doesn't know that tags is a relation.
                retval = cls._default_manager.prefetch_related("tags").get(name=name)  # type: ignore[misc]
                verbose_logger.debug(
                    "fetched and cached %s name: %s",
                    class_name,
                    name,
                )
                return retval
            except cls.DoesNotExist as e:
                verbose_logger.debug(
                    "no %s object found for name: %s",
                    class_name,
                    name,
                )
                raise cls.DoesNotExist(f"{class_name} object with name '{name}' does not exist.") from e
            except cls.MultipleObjectsReturned as e:
                # DEBUG: the raise tells the caller, which decides whether it is an error. A save of a
                # row whose name other rows share, e.g. one user's profiles in several accounts,
                # expects it: see invalidate_cached_name().
                verbose_logger.debug(
                    "Multiple %s objects found for name '%s'.",
                    class_name,
                    name,
                )
                raise cls.MultipleObjectsReturned(f"Multiple {class_name} objects found for name '{name}'.") from e

        return _get_object_by_name

    @classmethod
    def get_cached_object(
        cls, *args, invalidate: Optional[bool] = False, pk: Optional[int] = None, name: Optional[str] = None, **kwargs
    ) -> "MetaDataModel":
        """
        Retrieve a model instance by primary key or name, using caching to optimize performance.

        This method is selectively overridden in models that inherit from MetaDataModel to provide class-specific
        function parameters.

        **Example**

        .. code-block:: python

            # Retrieve by primary key
            instance = MyModel.get_cached_object(pk=1)
            # Retrieve by name
            instance = MyModel.get_cached_object(name="exampleName")

        :param args: Accepted for the subclasses' signature, and ignored.
        :param invalidate: Whether to drop the cached row, and read it again from the database.
        :param pk: The primary key of the model instance to retrieve.
        :param name: The name of the model instance to retrieve, which takes precedence over ``pk``.
        :param kwargs: Passed on to :meth:`TimestampedModel.get_cached_object` for a lookup by pk.
        :returns: The model instance.
        :raises NotImplementedError: if called on an abstract model class.
        :raises ~django.core.exceptions.ObjectDoesNotExist: the model's ``DoesNotExist``, if neither
            ``pk`` nor ``name`` is given, or no row matches.
        :raises ~django.core.exceptions.MultipleObjectsReturned: the model's
            ``MultipleObjectsReturned``, if several rows have the name.
        """

        if cls._meta.abstract:
            raise NotImplementedError(
                "get_cached_object() must be called on a concrete model class, not an abstract base class."
            )

        if not pk and not name:
            raise cls.DoesNotExist(f"Must provide either 'pk' or 'name' to retrieve a {cls.__name__} object.")

        verbose_logger.debug("called with pk: %s, name: %s, invalidate: %s", pk, name, invalidate)
        object_by_name = cls._cached_by_name()

        # without a name there is no lookup, so no entry to invalidate.
        if invalidate and name:
            object_by_name.invalidate(name, cls.__name__)

        if name:
            # same args as invalidate() above, so that both produce the same cache key
            return object_by_name(name, cls.__name__)

        # TimestampedModel.get_cached_object() takes no positional arguments after cls.
        return super().get_cached_object(invalidate=invalidate, pk=pk, **kwargs)  # type: ignore[return-value]

    @classmethod
    def get_cached_objects(cls, invalidate: Optional[bool] = False, **kwargs) -> QuerySet["MetaDataModel"]:
        """
        Retrieve model instances using caching to optimize performance.

        This method is selectively overridden in models that inherit from
        MetaDataModel to provide class-specific function parameters.

        **Example**

        .. code-block:: python

            # Retrieve all instances
            instances = MyModel.get_cached_objects()

        :param invalidate: Whether to invalidate the cache for this retrieval.
        :param kwargs: Passed on to :meth:`TimestampedModel.get_cached_objects`.
        :returns: A queryset of all model instances.
        :raises NotImplementedError: if called on an abstract model class.
        """
        verbose_logger.debug("called for %s with invalidate=%s", cls.__name__, invalidate)

        if cls._meta.abstract:
            raise NotImplementedError(
                "get_cached_objects() must be called on a concrete model class, not an abstract base class."
            )

        return super().get_cached_objects(invalidate=invalidate, **kwargs)  # type: ignore

    def save(self, *args, **kwargs):
        """
        Validate and save the model instance, write its pending annotations, and invalidate its caches.

        :meth:`TimestampedModel.save` validates the instance first, and saves nothing if the validation fails. Then the
        annotations assigned since the last save are written. When an existing row of a direct subclass of MetaDataModel
        is saved, its cached copies, by primary key and by name, are invalidated. If the row was renamed, so is the copy
        under its old name.

        A subclass that overrides this method must call ``super().save(*args, **kwargs)``.

        **Example**

        .. code-block:: python

            obj = MyModel(name="Example")
            obj.save()  # calls validate() before saving

        :param args: Positional arguments, forwarded to Django's ``save()``.
        :param kwargs: Keyword arguments, forwarded to Django's ``save()``.
        :raises SmarterValueError: if validation fails.
        """
        is_new = self.pk is None
        super().save(*args, **kwargs)
        self.save_annotations()
        if not is_new and type(self).__bases__[0] == MetaDataModel:
            self.__class__.get_cached_object(invalidate=True, pk=self.pk)  # type: ignore
            # a blank name, e.g. a UserProfile created by the oauth pipeline, was never cached by name,
            # and get_cached_object() refuses to look one up.
            if self.name:
                self.invalidate_cached_name(self.name)
            # a rename leaves the old name's cached copy behind, which would still return this row.
            loaded_name = self._loaded_name
            if loaded_name and loaded_name != self.name:
                self.invalidate_cached_name(loaded_name)
        self._loaded_name = self.name

    @classmethod
    def from_db(cls, db: Optional[str], field_names: Collection[str], values: Collection[Any], **kwargs: Any) -> Self:
        """
        Load a row, and remember its name, so that :meth:`save` can tell a rename.

        :param db: The database alias.
        :param field_names: The loaded fields' names.
        :param values: The loaded fields' values.
        :param kwargs: Passed on to Django's, e.g. the ``fetch_mode`` that Django's type stubs already declare.
        :returns: The instance.
        """
        instance = super().from_db(db, field_names, values, **kwargs)
        # a deferred name is not loaded, and is not read here, which would query it.
        instance._loaded_name = instance.__dict__.get("name")
        return instance

    @classmethod
    def invalidate_cached_name(cls, name: str) -> None:
        """
        Drop the cached copy of the row that had ``name``.

        :meth:`get_cached_object` with ``invalidate=True`` drops it, then looks the name up again. That
        lookup fails when no row has the name any more, e.g. after a rename, or when several rows share
        it, e.g. the profiles of one user in several accounts. Either way the cached copy is already
        gone, so the failure is ignored.

        :param name: The name the row was cached by.
        """
        try:
            cls.get_cached_object(invalidate=True, name=name)  # type: ignore
        except (cls.DoesNotExist, cls.MultipleObjectsReturned):
            pass

    def __str__(self) -> str:
        """
        Return the instance's pk and name, e.g. ``1 example``.

        :returns: The short description of the row.
        """
        return f"{self.pk} {self.name}"

    def __repr__(self) -> str:
        """
        Return the model's class name, pk, name and timestamps, for debugging.

        :returns: The description of the row.
        """
        return f"<{self.__class__.__name__} pk={self.pk} name={self.name} created_at={self.created_at} updated_at={self.updated_at}>"


__all__ = ["MetaDataModel"]
