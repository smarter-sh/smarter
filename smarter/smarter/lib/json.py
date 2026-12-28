"""
A replacement for the standard library's :mod:`json`, with an encoder for the types that Smarter uses.

:func:`dumps` differs from :func:`json.dumps` in its defaults:

- The encoder is :class:`SmarterJSONEncoder`, which supports dates and times, decimals, UUIDs, sets, Django's lazy
  strings, Pydantic urls and taggit's tags.
- The indentation is 2 spaces.
- Values that the encoder doesn't support are converted with :class:`str`.

:class:`~json.JSONDecodeError`, :class:`~json.JSONDecoder`, :func:`~json.load` and :func:`~json.loads` are those of the
standard library.
"""

import datetime
import decimal
import functools
import json
import logging as std_logging
import uuid
from collections.abc import Callable

# pylint: disable=unused-import
from json import (  # unmodified re-export
    JSONDecodeError,
    JSONDecoder,
    load,
    loads,
)
from typing import Any, Optional

from django.utils.functional import Promise
from pydantic import HttpUrl


@functools.cache
def _logger():
    """
    Return the logger of this module.

    The import is deferred to avoid a circular import, because :mod:`smarter.lib.logging` imports this module.

    :returns: The wrapped logger.
    """
    # pylint: disable=import-outside-toplevel
    from .logging.waffle_switched_logger import WaffleSwitchedLoggerWrapper

    return WaffleSwitchedLoggerWrapper(std_logging.getLogger(__name__))


def _get_duration_components(duration: datetime.timedelta) -> tuple[int, int, int, int, int]:
    """
    Split a timedelta into its components.

    :param duration: The timedelta.
    :returns: A tuple of days, hours, minutes, seconds and microseconds.
    """
    days = duration.days
    seconds = duration.seconds
    microseconds = duration.microseconds

    minutes = seconds // 60
    seconds %= 60

    hours = minutes // 60
    minutes %= 60

    components = (days, hours, minutes, seconds, microseconds)
    return components


def is_aware(value: datetime.datetime | datetime.time) -> bool:
    """
    Return whether a datetime or time is timezone-aware.

    See https://docs.python.org/library/datetime.html#datetime.tzinfo for the definition.

    :param value: The datetime or time.
    :returns: True if ``value.utcoffset()`` is not None.
    """
    offset = value.utcoffset()
    return offset is not None


def duration_iso_string(duration: datetime.timedelta) -> str:
    """
    Format a timedelta as an ISO 8601 duration, e.g. ``P1DT02H03M04.000005S``.

    :param duration: The timedelta. If it is negative, the result begins with ``-``.
    :returns: The duration.
    """
    if duration < datetime.timedelta(0):
        sign = "-"
        duration *= -1
    else:
        sign = ""

    days, hours, minutes, seconds, microseconds = _get_duration_components(duration)
    ms = ""
    if microseconds:
        ms = f".{microseconds:06d}"
    iso_string = f"{sign}P{days}DT{hours:02d}H{minutes:02d}M{seconds:02d}{ms}S"
    return iso_string


def _is_class(o: object, module: str, *names: str) -> bool:
    """
    Return whether a value is an instance of a class that is identified by its name.

    This avoids importing the class, which may not be possible before Django's apps are ready.

    :param o: The value.
    :param module: The dotted name of the module that defines the class.
    :param names: The accepted class names.
    :returns: True if the class of ``o`` is defined in ``module`` and has one of the names.
    """
    value_class = type(o)
    if value_class.__name__ not in names:
        return False
    class_module = getattr(value_class, "__module__", None)
    return class_module == module


def _datetime_iso_string(value: datetime.datetime) -> str:
    """
    Format a datetime according to the ECMA-262 date time string format.

    Microseconds are truncated to milliseconds, and a UTC offset of ``+00:00`` is replaced by ``Z``.

    :param value: The datetime.
    :returns: The formatted datetime, e.g. ``2025-12-01T12:34:56.789Z``.
    """
    r = value.isoformat()
    if value.microsecond:
        # isoformat() writes six digits of microseconds at characters 20 to 25, e.g.
        # 2025-12-01T12:34:56.789012: r[:23] keeps up to the milliseconds, r[26:] keeps the UTC offset.
        r = r[:23] + r[26:]
    if r.endswith("+00:00"):
        r = r.removesuffix("+00:00") + "Z"
    return r


def _time_iso_string(value: datetime.time) -> str:
    """
    Format a time in ISO 8601 format, with microseconds truncated to milliseconds.

    :param value: The time.
    :returns: The formatted time, e.g. ``12:34:56.789``.
    :raises ValueError: If the time is timezone-aware.
    """
    if is_aware(value):
        raise ValueError("JSON can't represent timezone-aware times.")
    r = value.isoformat()
    if value.microsecond:
        # r[:12] keeps HH:MM:SS.mmm, the time up to the milliseconds.
        r = r[:12]
    return r


class SmarterJSONEncoder(json.JSONEncoder):
    """
    JSON encoder that supports the types that Smarter uses.

    In addition to the types that :class:`json.JSONEncoder` supports, it encodes dates and times, decimals, UUIDs, sets,
    Django's lazy strings and generic relations, Pydantic urls, and taggit's tags. It is the default encoder of
    :func:`dumps`, and can be used as the ``encoder`` of a Django ``JSONField``.
    """

    def default(self, o: Any) -> Any:
        """
        Return a serializable representation of a value.

        Dates, times and durations are represented in ISO 8601 format, sets and generic relations as lists, tags as
        their names, and decimals, UUIDs, urls and lazy strings as strings.

        :param o: The value.
        :returns: The representation.
        :raises ValueError: If the value is a timezone-aware time.
        :raises TypeError: If the type isn't supported.
        """
        # Types that json.JSONEncoder handles itself never reach default(). When called
        # directly, pass them to super().default(), which raises TypeError.
        if isinstance(o, (str, int, float, type(None), bool)):
            return super().default(o)
        # See "Date Time String Format" in the ECMA-262 specification.
        elif isinstance(o, datetime.datetime):
            return _datetime_iso_string(o)
        elif isinstance(o, datetime.date):
            return o.isoformat()
        elif isinstance(o, datetime.time):
            return _time_iso_string(o)
        elif isinstance(o, datetime.timedelta):
            return duration_iso_string(o)
        elif isinstance(o, (decimal.Decimal, uuid.UUID, Promise)):
            return str(o)
        elif isinstance(o, set):
            return list(o)
        elif isinstance(o, HttpUrl):
            return str(o)
        else:
            return self._default_by_class_name(o)

    def _default_by_class_name(self, o: Any) -> Any:
        """
        Return a serializable representation of a generic relation, or of a tag or tag manager of taggit.

        These types are identified by name, because they can't be imported before Django's apps are ready.

        :param o: The value.
        :returns: A list of objects for a generic relation, a list of names for a tag manager, or the name of a tag.
        :raises TypeError: If the type isn't supported.
        """
        # Handle Django's GenericRelatedObjectManager and Django's
        # TaggableManager without importing them directly in order to avoid
        # import timing issues during startup.
        if _is_class(o, "django.contrib.contenttypes.fields", "GenericRelatedObjectManager"):
            return list(o.all())

        # Handle TaggedItem
        if _is_class(o, "taggit.models", "Tag"):
            # e.g. a TaggableManager field of model_to_dict(), which is a list of Tags.
            return o.name
        if _is_class(o, "taggit.models", "TaggedItem"):
            retval = o.tag.name
            _logger().debug("Serializing TaggedItem with tag: %s", retval)
            return retval

        # Handle TaggableManager
        if _is_class(o, "taggit.managers", "TaggableManager", "_TaggableManager"):
            retval = list(o.all().values_list("name", flat=True))
            _logger().debug("Serializing TaggableManager with tags: %s", retval)
            return retval

        return super().default(o)


@functools.cache
def with_str_fallback(encoder_class: type[json.JSONEncoder]) -> type[json.JSONEncoder]:
    """
    Return a subclass of an encoder that converts unsupported values with :class:`str`.

    Values that the encoder supports are encoded as before. The subclass is cached for each encoder class.

    :param encoder_class: The encoder class.
    :returns: The subclass.
    """

    # mypy can't check a base class that is a variable; encoder_class is a JSONEncoder subclass.
    class StrFallbackEncoder(encoder_class):  # type: ignore[valid-type,misc]
        """Encoder that converts values with :class:`str` if ``encoder_class`` doesn't support them."""

        def default(self, o: Any) -> Any:
            """
            Return a serializable representation of a value.

            :param o: The value.
            :returns: The representation by ``encoder_class``, or ``str(o)`` if it doesn't support the type.
            """
            try:
                return super().default(o)
            except TypeError:
                return str(o)

    StrFallbackEncoder.__name__ = f"{encoder_class.__name__}WithStrFallback"
    return StrFallbackEncoder


def dumps(
    obj: object,
    *,
    skipkeys: bool = False,
    ensure_ascii: bool = True,
    check_circular: bool = True,
    allow_nan: bool = True,
    cls: type[json.JSONEncoder] | None = None,
    indent: int | str | None = None,
    separators: tuple[str, str] | None = None,
    default: Callable[[object], object] | None = None,
    sort_keys: bool = False,
    **kw: object,
) -> str:
    """
    Serialize a value to a JSON string.

    The parameters are those of :func:`json.dumps`, with the following defaults:

    - ``cls`` is :class:`SmarterJSONEncoder`.
    - ``indent`` is 2.
    - Unless ``default`` is given, values that the encoder doesn't support are converted with :class:`str`.

    :param obj: The value.
    :returns: The JSON string.
    """
    encoder_class = cls
    if encoder_class is None:
        encoder_class = SmarterJSONEncoder
    if default is None:
        # mypy checks a class against Hashable with its instances' __hash__, so it rejects any class.
        encoder_class = with_str_fallback(encoder_class)  # type: ignore[arg-type]

    if indent is None:
        indent = 2

    return json.dumps(
        obj,
        skipkeys=skipkeys,
        ensure_ascii=ensure_ascii,
        check_circular=check_circular,
        allow_nan=allow_nan,
        cls=encoder_class,
        indent=indent,
        separators=separators,
        default=default,
        sort_keys=sort_keys,
        **kw,
    )


def to_jsonable(obj: Any, cls: Optional[type[json.JSONEncoder]] = None) -> Any:
    """
    Convert a value to plain JSON data: dicts, lists, strings, numbers, booleans and None.

    The result is that of ``json.loads(dumps(obj))``, but the intermediate JSON isn't indented, which allows the
    standard library to use its faster C encoder.

    :param obj: The value.
    :param cls: The encoder class, by default :class:`SmarterJSONEncoder`. Values that it doesn't support are converted
        with :class:`str`.
    :returns: The JSON data.
    """
    encoder_class = cls
    if encoder_class is None:
        encoder_class = SmarterJSONEncoder
    # mypy checks a class against Hashable with its instances' __hash__, so it rejects any class.
    encoder_class = with_str_fallback(encoder_class)  # type: ignore[arg-type]
    text = json.dumps(obj, cls=encoder_class, separators=(",", ":"))
    data = json.loads(text)
    return data


__all__ = [
    "JSONDecodeError",
    "JSONDecoder",
    "SmarterJSONEncoder",
    "dumps",
    "load",
    "loads",
    "to_jsonable",
]
