"""Helpers of the request mixins: the request types, the logging switch, and the cached properties of a class."""

from functools import cache, cached_property
from typing import Optional, Union
from unittest.mock import MagicMock

from django.core.handlers.asgi import ASGIRequest
from django.http import HttpRequest
from rest_framework.request import Request as RestFrameworkRequest

from smarter.lib.django import waffle

SmarterRequestType = Optional[Union[RestFrameworkRequest, HttpRequest, ASGIRequest, MagicMock]]
"""Type alias for all Smarter request types."""

SMARTER_REQUEST_CLASSES = (RestFrameworkRequest, HttpRequest, ASGIRequest, MagicMock)
"""The classes of :data:`SmarterRequestType`, for ``isinstance()``."""


# pylint: disable=W0613
def should_log(level: int) -> bool:
    """
    Check if logging should be done based on the waffle switch.

    :param level: The log level of the message. It is ignored: the switch turns every level on or off.
    :returns: True if the ``REQUEST_MIXIN_LOGGING`` waffle switch is active.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.REQUEST_MIXIN_LOGGING)


@cache
def cached_property_names(cls: type) -> frozenset[str]:
    """
    Return the names of a class's ``@cached_property`` attributes, including inherited ones.

    A class's attributes don't change after it is defined, so each class is inspected once.

    :param cls: The class.
    :returns: The attribute names.
    """
    names = set()
    for klass in cls.__mro__:
        for name, value in vars(klass).items():
            if isinstance(value, cached_property):
                names.add(name)
    return frozenset(names)
