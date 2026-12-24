"""
Provide :func:`getSmarterLogger`, which returns a logger with optional Waffle switch control.

This function allows for dynamic control over logging output based on the state of specified
Waffle switches or a custom condition.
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
    Return a logger from Python's logging module, wrapped in a :class:`WaffleSwitchedLoggerWrapper`.

    The wrapper starts every message with the dotted name of the function or method that logged it.

    If any of ``any_switches``, ``all_switches`` or ``condition_func`` is provided, the
    logger only emits debug and info logs if at least one of the specified conditions is met.
    Warnings and above are always emitted (see
    :attr:`~smarter.lib.logging.waffle_switched_logger.WaffleSwitchedLoggerWrapper.REQUIRED_LOG_LEVEL`).

    :param name: The name of the logger to retrieve. If None, the root logger is returned.
    :param any_switches: An optional list of Waffle switch names to control logging output.
       Any switch in this list being active will enable logging output.
    :param all_switches: An optional list of Waffle switch names to control logging output.
       All switches in this list must be active to enable logging output.
    :param condition_func: An optional callable, called with the log level, that returns a boolean
       to control logging output. If provided, logging will only occur if this function returns True.
    :returns: The wrapped logger. Without switches or a condition, it logs at every level the logger
       is enabled for.
    """

    def eval_switches(level: int) -> bool:
        """Evaluate the combined conditions of any_switches, all_switches, and the optional condition_func."""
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
    Evaluate if any of the specified Waffle switches are active, for :func:`getSmarterLogger`.

    :param any_switches: The Waffle switch names, or None.
    :returns: True if ``any_switches`` is a non-empty list with at least one active switch.
    """
    if not isinstance(any_switches, list):
        return False
    if len(any_switches) == 0:
        return False
    any_active = any(switch_is_active(switch) for switch in any_switches)
    return any_active


def _all_switches_are_active(all_switches: Optional[list[str]]) -> bool:
    """
    Evaluate if all specified Waffle switches are active, for :func:`getSmarterLogger`.

    :param all_switches: The Waffle switch names, or None.
    :returns: True if ``all_switches`` is a non-empty list whose switches are all active.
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
    Evaluate the combined conditions of any_switches, all_switches, and the optional condition_func.

    The conditions are checked in that order, and the first one that is met decides.

    :param level: The log level of the message.
    :param any_switches: Waffle switch names, any of which enables logging, or None.
    :param all_switches: Waffle switch names, all of which enable logging together, or None.
    :param condition_func: A callable, called with ``level``, that enables logging, or None.
    :returns: True if logging is enabled for this message.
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
    Determine if any switch conditions or a condition function have been provided, for :func:`getSmarterLogger`.

    :param any_switches: Waffle switch names, or None.
    :param all_switches: Waffle switch names, or None.
    :param condition_func: A callable that controls logging, or None.
    :returns: True if either list of switches is non-empty, or ``condition_func`` is set.
    """
    if isinstance(any_switches, list) and len(any_switches) > 0:
        return True
    if isinstance(all_switches, list) and len(all_switches) > 0:
        return True
    return condition_func is not None
