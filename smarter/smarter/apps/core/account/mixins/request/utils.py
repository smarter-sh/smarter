"""
Helpers of the request mixins: the request types, the logging switch, and the cached properties of a class.

The layers of :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin` share them. They are in a module of
their own because every layer imports them, and none of them needs a layer.

- ``SmarterRequestType`` and ``SMARTER_REQUEST_CLASSES`` are the kinds of request that the mixin accepts: Django's,
  Django REST Framework's, and a test's ``MagicMock``.
- :func:`should_log` turns the mixins' log entries on and off with a waffle switch.
- :func:`cached_property_names` lists what must be cleared when an instance is given another request.
"""

from functools import cache, cached_property
from typing import Optional, Union
from unittest.mock import MagicMock

from django.core.handlers.asgi import ASGIRequest
from django.http import HttpRequest
from rest_framework.request import Request as RestFrameworkRequest

from smarter.lib.django import waffle

SmarterRequestType = Optional[Union[RestFrameworkRequest, HttpRequest, ASGIRequest, MagicMock]]
"""A request that the mixins accept: Django's, its ASGI form, Django REST Framework's, a test's mock, or None."""

SMARTER_REQUEST_CLASSES = (RestFrameworkRequest, HttpRequest, ASGIRequest, MagicMock)
"""The classes of :data:`SmarterRequestType`, for use with ``isinstance()``."""


# pylint: disable=W0613
def should_log(level: int) -> bool:
    """
    Return whether the request mixins log, which the ``REQUEST_MIXIN_LOGGING`` waffle switch decides.

    :param level: The log level of the message. It is ignored: the switch turns every level on or off.
    :returns: True if the switch is active.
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
