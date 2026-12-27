"""
Provide :class:`WaffleSwitchedLoggerWrapper`, the logger of every Smarter module.

The wrapper adds three features to a standard logger:

- **Caller names.** Each message is prefixed with the dotted name of the function or method that logged it, so call
  sites write only the message itself.
- **Conditional logging.** Messages below WARNING are emitted only if a condition is met, e.g. that a Waffle switch is
  active.
- **Anonymized users.** A Django user among the arguments of a message is logged as ``user <id>``, because a username is
  personal data. Pass the user itself, never ``user.username``.

Create a logger with :func:`~smarter.lib.logging.getSmarterLogger`:

.. code-block:: python

    from smarter.lib import logging
    from smarter.lib.django.waffle import SmarterWaffleSwitches

    logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])

    logger.info("called by %s", request.user)  # ... called by user 42
    logger.error("API request failed: %s", e)
"""

# The standard library's logging, not smarter.lib.logging: this module is imported while the
# smarter.lib.logging package is still initializing, so importing the package here would be circular.
import logging
import sys
from typing import Any, Callable, Optional

from django.core.exceptions import SynchronousOnlyOperation

from .utils import formatted_caller_name, prefixed_message


def loggable_argument(value: Any) -> Any:
    """
    Return the representation of a message's argument that may be written to the log.

    A Django user is replaced by its id, because ``str(user)`` is the username, which is often an email address or a
    person's name, and logs are stored, emailed and shown in the web console.

    ``request.user`` is a lazy object that queries the database on first access. If the query fails, e.g. in
    asynchronous code, the argument is replaced by a constant, so that the logging module doesn't evaluate it again.

    :param value: An argument of a log message.
    :returns: ``user <id>`` for a saved user, a constant for an anonymous, unsaved or unavailable user, or else
        ``value``.
    """
    try:
        # request.user is a lazy object, whose __class__ is that of the user inside. type() would miss it.
        value_class = value.__class__
        if not callable(getattr(value_class, "get_username", None)):
            return value
        user_id = value.pk
    except Exception:  # pylint: disable=broad-except
        return "unknown user"
    if user_id is None:
        # an AnonymousUser, or a user that isn't saved yet.
        return "anonymous or unsaved user"
    return f"user {user_id}"


CALLER_DEPTH = 2
"""The number of stack frames between :meth:`WaffleSwitchedLoggerWrapper._log` and the code that logs the message."""


class WaffleSwitchedLoggerWrapper:
    """
    Wrap a standard logger with caller names, conditional logging and anonymized users.

    Attributes that the wrapper doesn't define are those of the wrapped logger, so the wrapper can be used in its place.
    Create instances with :func:`~smarter.lib.logging.getSmarterLogger`.

    :param logger: The logger to wrap. If it is itself a wrapper, its underlying logger is wrapped instead.
    :param condition_func: A callable that receives the log level and returns whether to emit the message. If None, the
        level of the wrapped logger alone determines this.
    """

    REQUIRED_LOG_LEVEL = logging.WARNING
    """Log entries are always emitted at this level and above, whatever the condition says."""

    def __init__(
        self,
        logger: "logging.Logger | WaffleSwitchedLoggerWrapper",
        condition_func: Optional[Callable[[int], bool]] = None,
    ):
        if isinstance(logger, WaffleSwitchedLoggerWrapper):
            # wrap the logger itself, so that a message isn't prefixed twice, nor gated by both conditions.
            logger = logger._logger  # pylint: disable=protected-access
        self._logger: logging.Logger = logger
        self._condition_func = condition_func

    def should_log(self, level: int = logging.DEBUG) -> bool:
        """
        Return whether the wrapped logger's level and the condition allow a message.

        :param level: The log level of the message.
        :returns: False if the wrapped logger is not enabled for ``level``, or if the condition isn't met. A condition
            that queries the database from asynchronous code counts as not met.
        """
        if not self._logger.isEnabledFor(level):
            return False

        if self._condition_func:
            try:
                return self._condition_func(level)
            except SynchronousOnlyOperation:
                return False

        return True

    def _log(self, level: int, msg: Any, args: tuple, kwargs: dict, prefix_format: Optional[str] = None) -> None:
        """
        Emit a message, prefixed with the name of its caller, if the condition allows it.

        This method must be called directly by a public logging method, because it finds the caller :data:`CALLER_DEPTH`
        frames up the stack. The ``stacklevel`` argument is adjusted accordingly, so that the ``funcName`` and
        ``lineno`` of the record are those of the caller.

        :param level: The log level.
        :param msg: The message, with %-style placeholders.
        :param args: The arguments of the message, each of which is passed through :func:`loggable_argument`.
        :param kwargs: Keyword arguments for the wrapped logger, e.g. ``exc_info`` or ``extra``.
        :param prefix_format: An ANSI format code for the caller's name, or None for the default color.
        """
        if level < self.REQUIRED_LOG_LEVEL and not self.should_log(level):
            return
        if not self._logger.isEnabledFor(level):
            return
        stacklevel = kwargs.pop("stacklevel", 1)
        try:
            caller = sys._getframe(CALLER_DEPTH + stacklevel - 1)  # pylint: disable=protected-access
            prefix = formatted_caller_name(caller, prefix_format)
            msg = prefixed_message(prefix, msg, has_args=bool(args))
        except (ValueError, AttributeError):
            # the stack is shallower than stacklevel says. log the message as it is.
            pass
        args = tuple(loggable_argument(arg) for arg in args)
        self._logger.log(level, msg, *args, stacklevel=stacklevel + CALLER_DEPTH, **kwargs)

    def debug(self, msg: Any, *args, prefix_format: Optional[str] = None, **kwargs):
        """
        Log a message at DEBUG level, if the condition is met.

        :param msg: The message, with %-style placeholders.
        :param args: The arguments of the message.
        :param prefix_format: An ANSI format code for the caller's name, e.g. ``SmarterFormattedText.BOLD_DARK_BLUE``.
        :param kwargs: Keyword arguments for the wrapped logger.
        """
        self._log(logging.DEBUG, msg, args, kwargs, prefix_format)

    def info(self, msg: Any, *args, prefix_format: Optional[str] = None, **kwargs):
        """
        Log a message at INFO level, if the condition is met.

        :param msg: The message, with %-style placeholders.
        :param args: The arguments of the message.
        :param prefix_format: An ANSI format code for the caller's name, e.g. ``SmarterFormattedText.BOLD_DARK_BLUE``.
        :param kwargs: Keyword arguments for the wrapped logger.
        """
        self._log(logging.INFO, msg, args, kwargs, prefix_format)

    def warning(self, msg: Any, *args, prefix_format: Optional[str] = None, **kwargs):
        """
        Log a message at WARNING level, regardless of the condition.

        :param msg: The message, with %-style placeholders.
        :param args: The arguments of the message.
        :param prefix_format: An ANSI format code for the caller's name, e.g. ``SmarterFormattedText.BOLD_DARK_BLUE``.
        :param kwargs: Keyword arguments for the wrapped logger.
        """
        self._log(logging.WARNING, msg, args, kwargs, prefix_format)

    def error(self, msg: Any, *args, prefix_format: Optional[str] = None, **kwargs):
        """
        Log a message at ERROR level, regardless of the condition.

        :param msg: The message, with %-style placeholders.
        :param args: The arguments of the message.
        :param prefix_format: An ANSI format code for the caller's name, e.g. ``SmarterFormattedText.BOLD_DARK_BLUE``.
        :param kwargs: Keyword arguments for the wrapped logger.
        """
        self._log(logging.ERROR, msg, args, kwargs, prefix_format)

    def critical(self, msg: Any, *args, prefix_format: Optional[str] = None, **kwargs):
        """
        Log a message at CRITICAL level, regardless of the condition.

        :param msg: The message, with %-style placeholders.
        :param args: The arguments of the message.
        :param prefix_format: An ANSI format code for the caller's name, e.g. ``SmarterFormattedText.BOLD_DARK_BLUE``.
        :param kwargs: Keyword arguments for the wrapped logger.
        """
        self._log(logging.CRITICAL, msg, args, kwargs, prefix_format)

    def exception(self, msg: Any, *args, exc_info=True, prefix_format: Optional[str] = None, **kwargs):
        """
        Log a message at ERROR level with the traceback of the current exception, regardless of the condition.

        :param msg: The message, with %-style placeholders.
        :param args: The arguments of the message.
        :param exc_info: Whether to include the traceback.
        :param prefix_format: An ANSI format code for the caller's name, e.g. ``SmarterFormattedText.BOLD_DARK_BLUE``.
        :param kwargs: Keyword arguments for the wrapped logger.
        """
        kwargs["exc_info"] = exc_info
        self._log(logging.ERROR, msg, args, kwargs, prefix_format)

    def log(self, level: int, msg: Any, *args, prefix_format: Optional[str] = None, **kwargs):
        """
        Log a message at the given level.

        The condition applies to levels below :attr:`REQUIRED_LOG_LEVEL`.

        :param level: The log level, e.g. ``logging.INFO``.
        :param msg: The message, with %-style placeholders.
        :param args: The arguments of the message.
        :param prefix_format: An ANSI format code for the caller's name, e.g. ``SmarterFormattedText.BOLD_DARK_BLUE``.
        :param kwargs: Keyword arguments for the wrapped logger.
        """
        self._log(level, msg, args, kwargs, prefix_format)

    def __getattr__(self, name: str) -> Any:
        """
        Return an attribute of the wrapped logger, for any attribute that the wrapper doesn't define.

        :param name: The name of the attribute, e.g. ``handlers``.
        :returns: The attribute of the wrapped logger.
        :raises AttributeError: If the wrapped logger doesn't have the attribute either.
        """
        if name == "_logger":
            # not yet set, e.g. during copy or unpickling. avoid infinite recursion.
            raise AttributeError(name)
        return getattr(self._logger, name)

    def __repr__(self) -> str:
        """
        Return the names of the class and of the wrapped logger, for debugging.

        :returns: The string representation.
        """
        return f"<{self.__class__.__name__} logger={self._logger.name}>"

    def set_condition(self, condition_func: Callable[[int], bool]) -> None:
        """
        Replace the condition.

        :param condition_func: A callable that receives the log level and returns whether to emit the message.
        """
        self._condition_func = condition_func

    def getEffectiveLevel(self) -> int:
        """
        Return the effective level of the wrapped logger.

        :returns: The level, e.g. ``logging.INFO``.
        """
        return self._logger.getEffectiveLevel()


__all__ = [
    "WaffleSwitchedLoggerWrapper",
]
