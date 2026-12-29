"""
Create the loggers of the platform.

Every module creates its logger with :func:`getSmarterLogger` instead of ``logging.getLogger()``:

.. code-block:: python

    from smarter.lib import logging
    from smarter.lib.django.waffle import SmarterWaffleSwitches

    logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.API_LOGGING])

The platform has too many debug messages to read all of them at once. The waffle switches allow an administrator to
enable those of a single subsystem while the platform runs. Warnings and errors are always logged.
"""

from logging import getLogger
from typing import Callable, Optional

from smarter.lib.django.waffle import switch_is_active

from .waffle_switched_logger import WaffleSwitchedLoggerWrapper


def getSmarterLogger(
    name: Optional[str] = None,
    any_switches: Optional[list[str]] = None,
    all_switches: Optional[list[str]] = None,
    condition_func: Optional[Callable[[int], bool]] = None,
) -> WaffleSwitchedLoggerWrapper:
    """
    Return a logger, wrapped in a :class:`WaffleSwitchedLoggerWrapper`.

    The wrapper prefixes each message with the dotted name of the function or method that logged it.

    If ``any_switches``, ``all_switches`` or ``condition_func`` is given, messages below
    :attr:`~smarter.lib.logging.waffle_switched_logger.WaffleSwitchedLoggerWrapper.REQUIRED_LOG_LEVEL` are emitted only
    while at least one of these conditions is met. Warnings and errors are always emitted.

    :param name: The name of the logger, or None for the root logger.
    :param any_switches: Names of Waffle switches. The condition is met while any of them is active.
    :param all_switches: Names of Waffle switches. The condition is met while all of them are active.
    :param condition_func: A callable that receives the log level and returns whether the condition is met.
    :returns: The wrapped logger.
    """

    def eval_switches(level: int) -> bool:
        """
        Return whether a message of the given level is emitted.

        :param level: The level, e.g. ``logging.DEBUG``.
        :returns: True if one of the logger's conditions is met.
        """
        result = _evaluate_switches(level, any_switches, all_switches, condition_func)
        return result

    logger = getLogger(name)

    if _switches_are_provided(any_switches, all_switches, condition_func):
        return WaffleSwitchedLoggerWrapper(logger, eval_switches)
    # no condition: the wrapper logs at every level the logger is enabled for, and still starts each
    # message with its caller's name.
    return WaffleSwitchedLoggerWrapper(logger)


def _any_switch_is_active(any_switches: Optional[list[str]]) -> bool:
    """
    Return whether at least one of the Waffle switches is active.

    :param any_switches: The names of the switches, or None.
    :returns: True if a switch is active. False if there are no switches.
    """
    if not isinstance(any_switches, list):
        return False
    if len(any_switches) == 0:
        return False
    any_active = any(switch_is_active(switch) for switch in any_switches)
    return any_active


def _all_switches_are_active(all_switches: Optional[list[str]]) -> bool:
    """
    Return whether all of the Waffle switches are active.

    :param all_switches: The names of the switches, or None.
    :returns: True if every switch is active. False if there are no switches.
    """
    if not isinstance(all_switches, list):
        return False
    if len(all_switches) == 0:
        return False
    all_active = all(switch_is_active(switch) for switch in all_switches)
    return all_active


def _evaluate_switches(
    level: int,
    any_switches: Optional[list[str]],
    all_switches: Optional[list[str]],
    condition_func: Optional[Callable[[int], bool]],
) -> bool:
    """
    Return whether any of the conditions of a logger is met.

    :param level: The log level of the message.
    :param any_switches: Names of Waffle switches, of which one must be active, or None.
    :param all_switches: Names of Waffle switches, which must all be active, or None.
    :param condition_func: A callable that receives ``level`` and returns whether to log, or None.
    :returns: True if at least one condition is met.
    """
    any_switches_result = _any_switch_is_active(any_switches)
    if any_switches_result:
        return any_switches_result
    all_switches_result = _all_switches_are_active(all_switches)
    if all_switches_result:
        return all_switches_result
    if condition_func is None:
        return False
    condition_result = condition_func(level)
    return condition_result


def _switches_are_provided(
    any_switches: Optional[list[str]],
    all_switches: Optional[list[str]],
    condition_func: Optional[Callable[[int], bool]],
) -> bool:
    """
    Return whether a logger has any condition.

    :param any_switches: Names of Waffle switches, or None.
    :param all_switches: Names of Waffle switches, or None.
    :param condition_func: A callable that controls logging, or None.
    :returns: True if either list is non-empty, or ``condition_func`` is set.
    """
    if isinstance(any_switches, list) and len(any_switches) > 0:
        return True
    if isinstance(all_switches, list) and len(all_switches) > 0:
        return True
    return condition_func is not None
