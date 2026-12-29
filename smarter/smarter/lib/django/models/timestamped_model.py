"""
The base class of the platform's Django models.

:class:`TimestampedModel` provides what every model needs: the times of its creation and last change, validation before
each save, an identifier for URLs that doesn't look like a sequential number, and a lookup by primary key that uses the
cache. The cache matters because a single prompt reads the same few rows many times, e.g. the LLMClient, its Provider
and its Account.
"""

import base64
import binascii
import datetime
import re
from functools import cached_property
from typing import ClassVar, Optional

from cache_results import cache_results
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import models
from django.db.models.query import QuerySet
from django.forms.models import model_to_dict
from django.utils.timezone import is_aware, make_aware

from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterValueError
from smarter.common.mixins import SmarterHelperMixin
from smarter.lib import logging
from smarter.lib.json import to_jsonable
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__)
cache_prefix = f"{__name__}."
"""The dotted name of this module, as a prefix of cache keys."""


# pylint: disable=W0613
def should_log_verbose(level: int) -> bool:
    """
    Return whether the detailed messages of this module are logged.

    It is the condition of :data:`verbose_logger`.

    :param level: The log level of the message, which is ignored.
    :returns: The value of ``smarter_settings.verbose_logging``.
    """
    return smarter_settings.verbose_logging


verbose_logger = logging.WaffleSwitchedLoggerWrapper(logger, should_log_verbose)
"""A logger for messages about individual lookups, which are too frequent for ordinary debugging."""


class TimestampedModel(models.Model, SmarterHelperMixin):
    """
    The abstract base class of Smarter's models, which provides timestamps, validation, hashed ids and cached lookups.

    - ``created_at`` and ``updated_at`` are maintained automatically.
    - :meth:`save` calls :meth:`validate`, which subclasses override to add validation rules. A subclass that overrides
      :meth:`save` must call ``super().save()``.
    - :attr:`hashed_id` and :attr:`record_locator` are encoded forms of the primary key for use in URLs.
    - :meth:`get_cached_object` retrieves an instance through the cache.

    **Example:**

    .. code-block:: python

        from smarter.lib.django.models import TimestampedModel

        class MyModel(TimestampedModel):
            name = models.CharField(max_length=100)

        obj = MyModel.objects.create(name="Example")
        print(obj.created_at)
        print(obj.elapsed_updated)  # seconds since the last update
    """

    HASH_PREFIX = "r"
    """The first character of a hashed id, which distinguishes it from other parts of a URL."""

    HASH_SUFFIX = "x"
    """The last character of a hashed id."""

    HASH_FLOOR = 1000000
    """The number that is added to the primary key before encoding, so that it has at least seven digits."""

    _hash_regex = None
    """The compiled expression that :meth:`hash_regex` creates on its first call."""

    cache_expiration: ClassVar[int] = smarter_settings.subsystem_cache_expiration
    """The time, in seconds, for which :meth:`get_cached_object` caches a row."""
    id: int
    """
    The primary key, which Django adds to every concrete model.

    It is declared here without a value, so that type checkers know it. Django ignores such an annotation.
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        abstract = True

    created_at = models.DateTimeField(auto_now_add=True, null=True, editable=False, db_index=True)
    """The time at which the instance was created."""
    updated_at = models.DateTimeField(auto_now=True, null=True, editable=False, db_index=True)
    """The time at which the instance was last saved."""

    ###########################################################################
    # public methods for internal use.
    ###########################################################################

    @classmethod
    def hash_regex(cls) -> re.Pattern:
        """
        Return the regular expression that matches a hashed id in a URL path.

        The hashed id must be a complete path segment. Otherwise, the expression would also match parts of ordinary
        words, e.g. ``repo-ex`` in the host name ``repo-explorer``.

        Example:

        .. code-block:: python

            pattern = MyModel.hash_regex()
            pattern.search("/workbench/llm-clients/rMTAwMDAyNwx/prompt/")  # matches rMTAwMDAyNwx
            pattern.search("http://repo-explorer.example.com/")  # None

        :returns: The compiled regular expression.
        """
        if cls._hash_regex is None:
            prefix = re.escape(cls.HASH_PREFIX)
            suffix = re.escape(cls.HASH_SUFFIX)
            cls._hash_regex = re.compile(f"(?<![^/]){prefix}[A-Za-z0-9_-]+{suffix}(?![^/])")
        return cls._hash_regex

    @property
    def is_billable_resource(self) -> bool:
        """
        Whether the use of the resource incurs charges.

        The default is False. Subclasses override this property.

        :returns: True if the resource is billable.
        """
        return False

    @cached_property
    def ready(self) -> bool:
        """
        Whether the instance has a primary key, i.e. whether it has been saved to the database.

        The value is stored when it is first read, so it doesn't change if the instance is saved afterwards.

        :returns: True if the instance has a primary key.
        """
        return self.pk is not None

    @cached_property
    def hashed_id(self) -> str:
        """
        The encoded primary key, for use in URLs.

        The value is the URL-safe base64 encoding, without padding, of the decimal number ``id + HASH_FLOOR``, enclosed
        by ``HASH_PREFIX`` and ``HASH_SUFFIX``. It is an encoding rather than a hash, and can be decoded by anyone. It
        must therefore not be used for access control.

        Example:

        .. code-block:: python

            obj.id  # 27
            obj.hashed_id  # "rMTAwMDAyNwx"

        :returns: The hashed id.
        """
        id_value = int(self.id) + self.HASH_FLOOR  # type: ignore[union-attr]
        id_bytes = str(id_value).encode()
        encoded_bytes = base64.urlsafe_b64encode(id_bytes)
        encoded_text = encoded_bytes.decode()
        encoded = encoded_text.rstrip("=")
        padded_encoded = f"{self.HASH_PREFIX}{encoded}{self.HASH_SUFFIX}"
        return padded_encoded

    @classmethod
    def _decode_hashed_id(cls, hashed_id: str) -> int:
        """
        Decode a hashed id, whose prefix and suffix have already been verified.

        :param hashed_id: The hashed id.
        :returns: The primary key.
        :raises ValueError: If the hashed id is invalid. ``binascii.Error`` and ``UnicodeDecodeError`` are subclasses of
            ``ValueError``.
        """
        encoded_str = hashed_id[len(cls.HASH_PREFIX) : -len(cls.HASH_SUFFIX)]
        padding = "=" * (-len(encoded_str) % 4)
        padded_encoded_str = encoded_str + padding
        decoded_bytes = base64.urlsafe_b64decode(padded_encoded_str.encode())
        decoded_str = decoded_bytes.decode()
        retval = int(decoded_str) - cls.HASH_FLOOR
        return retval

    @classmethod
    def id_from_hashed_id(cls, hashed_id: str) -> Optional[int]:
        """
        Decode a hashed id.

        Example:

        .. code-block:: python

            MyModel.id_from_hashed_id("rMTAwMDAyNwx")  # 27

        :param hashed_id: The hashed id.
        :returns: The primary key, or None if the hashed id is invalid, in which case a warning is logged.
        """
        try:
            if not hashed_id.startswith(cls.HASH_PREFIX) or not hashed_id.endswith(cls.HASH_SUFFIX):
                logger.warning(
                    "Hashed ID '%s' does not start with '%s' or end with '%s'.",
                    hashed_id,
                    cls.HASH_PREFIX,
                    cls.HASH_SUFFIX,
                )
                return None
            retval = cls._decode_hashed_id(hashed_id)
            verbose_logger.debug(
                "decoded %s.hashed_id: %s to id: %d",
                cls.__name__,
                hashed_id,
                retval,
            )
            return retval
        except (binascii.Error, ValueError) as e:
            # The hashed id comes from a url, i.e. from the client, and every caller handles None.
            logger.warning(
                "Failed to decode %s.hashed_id '%s': %s",
                cls.__name__,
                hashed_id,
                e,
            )
            return None
        # pylint: disable=broad-except
        except Exception as e:
            logger.exception(
                "Unexpected error while decoding %s.hashed_id '%s': %s",
                cls.__name__,
                hashed_id,
                e,
            )
            return None

    @classmethod
    def find_hash(cls, value: str) -> Optional[str]:
        """
        Return the first hashed id in a URL path.

        A path segment that matches :meth:`hash_regex` but can't be decoded, e.g. ``rex``, is skipped. Pass only the
        path of a URL, since a host name can't be a hashed id.

        Example:

        .. code-block:: python

            MyModel.find_hash("/workbench/llm-clients/rMTAwMDAyNwx/prompt/")  # "rMTAwMDAyNwx"
            MyModel.find_hash("/api/v1/llm-clients/repo-ex/prompt/")  # None

        :param value: The URL path.
        :returns: The hashed id, or None if there is none.
        """
        verbose_logger.debug(
            "Searching for hashed ID in value: %s",
            value,
        )
        pattern = cls.hash_regex()
        retval = None
        for match in pattern.finditer(value):
            candidate = match.group(0)
            try:
                cls._decode_hashed_id(candidate)
            except ValueError:
                # binascii.Error and UnicodeDecodeError are both ValueErrors.
                verbose_logger.debug(
                    "Skipping '%s', which looks like a hashed ID but doesn't decode.",
                    candidate,
                )
                continue
            retval = candidate
            break
        if retval:
            verbose_logger.debug(
                "Found hashed ID: %s",
                retval,
            )
        else:
            verbose_logger.debug(
                "No hashed ID found in value: %s",
                value,
            )
        return retval

    ###########################################################################
    # public methods for public use.
    ###########################################################################

    def validate(self):
        """
        Validate the instance before it is saved.

        The default implementation does nothing. Subclasses override it, and raise a
        :exc:`~django.core.exceptions.ValidationError` or a :exc:`~smarter.common.exceptions.SmarterValueError` if the
        instance is invalid.
        """

    def save(self, *args, **kwargs):
        """
        Validate the instance with :meth:`validate`, and save it.

        If the validation fails, nothing is saved. The message of the exception contains the name of the model and the
        primary key, but not the values of the fields, since these can be confidential, and the message is logged and
        returned in API responses.

        :param args: Positional arguments for Django's ``save()``.
        :param kwargs: Keyword arguments for Django's ``save()``.
        :raises SmarterValueError: If the validation fails.
        """
        model_name = self.__class__.__name__
        try:
            self.validate()
        except (ValidationError, SmarterValueError) as e:
            raise SmarterValueError(
                f"TimestampedModel().save() validation error: {e} | model={model_name} pk={self.pk}"
            ) from e
        except Exception as e:
            raise SmarterValueError(
                f"TimestampedModel().save() unexpected error during validation: {e} | model={model_name} pk={self.pk}"
            ) from e
        super().save(*args, **kwargs)

    @cached_property
    def record_locator(self) -> str:
        """
        A unique identifier of the instance, which consists of the name of the model and the hashed id.

        :returns: The record locator, e.g. ``llmclient-rMTAwMDAyNwx``.
        """
        prefix = str(self.__class__.__name__).lower()
        return f"{prefix}-{self.hashed_id}"

    @classmethod
    def get_object_by_locator(cls, locator: str) -> Optional["TimestampedModel"]:
        """
        Return the instance with a given record locator.

        Example:

        .. code-block:: python

            obj = MyModel.objects.create()
            MyModel.get_object_by_locator(obj.record_locator) == obj  # True

        :param locator: The record locator.
        :returns: The instance, or None if the locator is invalid or the instance doesn't exist, in which case a warning
            is logged.
        """
        verbose_logger.debug(
            "Attempting to retrieve object with locator: %s",
            locator,
        )
        try:
            prefix = str(cls.__name__).lower()
            if not locator.startswith(f"{prefix}-"):
                logger.warning(
                    "Locator '%s' does not start with expected prefix '%s-'.",
                    locator,
                    prefix,
                )
                return None
            hashed_part = locator[len(prefix) + 1 :].lstrip("0")
            id_value = cls.id_from_hashed_id(hashed_part)
            if id_value is None:
                logger.warning(
                    "Failed to decode hashed part '%s' from locator '%s'.",
                    hashed_part,
                    locator,
                )
                return None
            obj = cls.get_cached_object(pk=id_value)
            if obj is None:
                logger.warning(
                    "No object found with ID %d decoded from locator '%s'.",
                    id_value,
                    locator,
                )
            else:
                verbose_logger.debug(
                    "Successfully retrieved object with ID %d from locator '%s'.",
                    id_value,
                    locator,
                )
            return obj  # type: ignore[return-value]
        except ObjectDoesNotExist:
            # get_cached_object() raises the model's DoesNotExist. The locator comes from the
            # client, so a row that doesn't exist is the client's error, e.g. a 404.
            logger.warning(
                "No %s found for locator '%s'.",
                cls.__name__,
                locator,
            )
            return None
        # pylint: disable=broad-except
        except Exception as e:
            logger.exception(
                "Unexpected error while retrieving object with locator '%s': %s",
                locator,
                e,
            )
            return None

    @property
    def elapsed_updated(self, dt=None) -> Optional[int]:
        """
        The time since the instance was last saved, in seconds.

        :param dt: The time to measure from, by default now. An attribute access can't pass it, so it is always now.
        :returns: The number of seconds, or None if the instance hasn't been saved.
        """
        utc = datetime.timezone.utc
        if not self.updated_at:
            return None

        if dt is None:
            dt = datetime.datetime.now(utc) if is_aware(self.updated_at) else datetime.datetime.now()
        if not isinstance(dt, datetime.datetime):
            raise TypeError(f"Expected a datetime object, got {type(dt)} instead.")

        updated = self.updated_at
        if is_aware(updated) and not is_aware(dt):
            dt = make_aware(dt, utc)
        elif not is_aware(updated) and is_aware(dt):
            updated = make_aware(updated, utc)

        delta = int(abs((updated - dt).total_seconds()))
        return delta

    def to_json(self) -> SmarterDictType:
        """
        Convert the instance to a dictionary that can be serialized as JSON, e.g. for a log message.

        Fields that aren't editable, such as the timestamps, are omitted. Foreign keys are represented by their ids.

        :returns: The values of the editable fields, ``record_locator`` and ``elapsed_updated``.
        :raises SmarterValueError: If the instance can't be serialized.
        """
        try:
            data = model_to_dict(self)
            data["record_locator"] = self.record_locator
            data["elapsed_updated"] = self.elapsed_updated
            return to_jsonable(data)
        except Exception as e:
            logger.exception(
                "Error serializing model to JSON. model=%s, pk=%s, exception: %s",
                self.__class__.__name__,
                self.pk,
                e,
            )
            raise SmarterValueError(f"Error serializing model to JSON: {e}") from e

    @classmethod
    def get_cached_object(
        cls, invalidate: Optional[bool] = False, pk: Optional[int] = None, **kwargs
    ) -> Optional[models.Model]:
        """
        Return the instance with a given primary key, from the cache if available.

        Subclasses override this method to support additional lookup parameters.

        **Example**

        .. code-block:: python

            instance = MyModel.get_cached_object(pk=1)

        :param invalidate: Whether to delete the cache entry first, so that the instance is read from the database.
        :param pk: The primary key.
        :param kwargs: Additional lookup parameters of subclasses, which this implementation ignores.
        :returns: The instance.
        :raises NotImplementedError: If the model is abstract.
        :raises ~django.core.exceptions.ObjectDoesNotExist: If ``pk`` is missing, or the instance doesn't exist.
        """

        if cls._meta.abstract:
            raise NotImplementedError(
                "get_cached_object() must be called on a concrete model class, not an abstract base class."
            )

        @cache_results(timeout=cls.cache_expiration)
        def _get_model_by_pk(pk: int, class_name: str = cls.__name__) -> Optional[models.Model]:
            """
            Read the instance from the database.

            The result is cached.

            :param pk: The primary key.
            :param class_name: The class's name, which is part of the cache key.
            :returns: The instance.
            :raises DoesNotExist: If there is no such instance, which isn't cached.
            """

            try:
                verbose_logger.debug(
                    "%s called with pk: %s, invalidate=%s",
                    class_name,
                    pk,
                    invalidate,
                )
                retval = cls._default_manager.get(pk=pk)
                verbose_logger.debug(
                    "fetched and cached %s pk: %s",
                    class_name,
                    pk,
                )
                return retval
            except cls.DoesNotExist as e:
                verbose_logger.debug(
                    "no object found for %s pk: %s",
                    class_name,
                    pk,
                )
                raise cls.DoesNotExist(f"{class_name} object with pk '{pk}' does not exist.") from e

        # without a pk there is no lookup, so no entry to invalidate.
        if invalidate and pk:
            _get_model_by_pk.invalidate(pk, cls.__name__)

        if not pk:
            verbose_logger.debug("called with no pk")
            raise cls.DoesNotExist(f"Must provide a 'pk' to retrieve a {cls.__name__} object.")

        # same args as invalidate() above, so that both produce the same cache key
        return _get_model_by_pk(pk, cls.__name__)

    @classmethod
    def get_cached_objects(cls, invalidate: Optional[bool] = False, **kwargs) -> QuerySet["TimestampedModel"]:
        """
        Return all instances of the model.

        This implementation doesn't use the cache, since it would store the entire table in Redis. Subclasses override
        it to support filters, e.g. by user profile, and cache the filtered results.

        **Example**

        .. code-block:: python

            instances = MyModel.get_cached_objects()

        :param invalidate: Whether to delete the cache entry first. It has no effect in this implementation.
        :param kwargs: Filters of subclasses, which this implementation ignores.
        :returns: The queryset.
        :raises NotImplementedError: If the model is abstract.
        """
        if cls._meta.abstract:
            raise NotImplementedError(
                "get_cached_objects() must be called on a concrete model class, not an abstract base class."
            )

        queryset = cls._default_manager.all()
        return queryset

    def __str__(self) -> str:
        """
        Return the name of the model and the primary key, e.g. ``LLMClient(id=1)``.

        :returns: The string representation.
        """
        return f"{self.__class__.__name__}(id={getattr(self, 'id', None)})"

    def __repr__(self) -> str:
        """
        Return the name of the model, the primary key and the timestamps.

        :returns: The string representation.
        """
        return f"<{self.__class__.__name__} id={getattr(self, 'id', None)} created_at={self.created_at} updated_at={self.updated_at}>"


__all__ = ["TimestampedModel"]
