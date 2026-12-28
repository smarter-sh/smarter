"""
Classes that add common behavior to other classes.

- :class:`~smarter.common.mixins.helper_mixin.SmarterHelperMixin` provides helper methods, e.g. for dictionaries and
  case conversion. Models, brokers, middleware and the unit tests inherit it.
- :class:`~smarter.common.mixins.middleware_mixin.SmarterMiddlewareMixin` is the base class of Smarter's middleware. It
  supports synchronous and asynchronous servers, and determines the address of a client.
- :class:`~smarter.common.mixins.singleton.Singleton` is a metaclass that limits a class to one instance.
- :class:`~smarter.common.mixins.helper_mixin.SmarterReadyState` contains the labels with which log messages report
  whether a component is ready.
"""

from .helper_mixin import SmarterHelperMixin, SmarterReadyState
from .middleware_mixin import SmarterMiddlewareMixin
from .singleton import Singleton

__all__ = [
    "Singleton",
    "SmarterHelperMixin",
    "SmarterMiddlewareMixin",
    "SmarterReadyState",
]
