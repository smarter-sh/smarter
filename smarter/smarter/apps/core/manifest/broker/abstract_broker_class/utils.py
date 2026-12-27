"""
The helper functions that several layers of the abstract broker use.

- :func:`should_log` connects the logger of each layer to the ``MANIFEST_LOGGING`` waffle switch, with which an operator
  can follow what the brokers do while the platform runs.
- :func:`first_arg_of_type` finds an object among a broker's positional arguments, which may be in any order.
"""

from typing import (
    Any,
    Iterable,
    Tuple,
    Union,
)

from smarter.lib.django import waffle


# pylint: disable=W0613
def should_log(level: int) -> bool:
    """
    Return whether this module logs, which it does while the ``MANIFEST_LOGGING`` waffle switch is on.

    :param level: The log level, which is ignored, because the switch applies to every level.
    :returns: True if the switch is on.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.MANIFEST_LOGGING)


def first_arg_of_type(args: Iterable[object], types: Union[type, Tuple[type, ...]]) -> Any:
    """
    Return the first positional argument that is an instance of a type, or None.

    A broker can be passed its request, user, account, user profile and manifest
    positionally, in any order, so :class:`AbstractBroker` finds each by its type.

    :param args: The positional arguments.
    :param types: The type, or a tuple of types, as for :func:`isinstance`.
    :returns: The first argument of that type, or None if there is none.
    """
    for arg in args:
        if isinstance(arg, types):
            return arg
    return None
