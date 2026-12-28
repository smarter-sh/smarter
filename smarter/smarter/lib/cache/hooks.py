"""
The hooks that integrate the cache-results PyPi package with Smarter's settings, logging and Pydantic models.

`cache-results <https://docs.cache-results.smarter.sh/>`__ depends only on Django. Its ``CACHE_RESULTS`` setting, in
``smarter/settings/base/cache.py``, refers to these hooks by their dotted paths:

- :func:`logging_enabled` and :func:`verbose_logging` control what the package logs. They follow the ``CACHE_LOGGING``
  waffle switch and ``smarter_settings.verbose_logging``.
- :class:`SmarterCacheKeyEncoder` adds support for Pydantic URLs and models as arguments of cached functions.
"""

from cache_results import CacheKeyEncoder
from pydantic import BaseModel, HttpUrl

from smarter.common.conf import smarter_settings


def logging_enabled() -> bool:
    """
    Return whether the package logs cache hits, misses and invalidations.

    :returns: True if the ``CACHE_LOGGING`` waffle switch is active.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active

    return switch_is_active(SmarterWaffleSwitches.CACHE_LOGGING)


def verbose_logging() -> bool:
    """
    Return whether the log messages include the arguments of the cached function.

    The package calls this only if :func:`logging_enabled` returns True.

    :returns: The value of ``smarter_settings.verbose_logging``.
    """
    return bool(smarter_settings.verbose_logging)


class SmarterCacheKeyEncoder(CacheKeyEncoder):
    """
    A cache key encoder that supports Pydantic URLs and models.

    A model is encoded as its class and its fields, in the same way as the package encodes a dataclass.
    """

    def default(self, o):
        """
        Encode a value that the JSON encoder doesn't support.

        :param o: The value.
        :returns: A JSON-serializable representation of the value.
        :raises cache_results.CacheKeyArgumentError: If the value has no deterministic representation.
        """
        if isinstance(o, HttpUrl):
            return str(o)
        if isinstance(o, BaseModel):
            return {
                "__model__": f"{type(o).__module__}.{type(o).__qualname__}",
                "fields": o.model_dump(mode="json"),
            }
        return super().default(o)


__all__ = ["SmarterCacheKeyEncoder", "logging_enabled", "verbose_logging"]
