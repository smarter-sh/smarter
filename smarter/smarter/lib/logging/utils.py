"""
Determine which function logged a message, so that each message in the log can be traced to its code.

A prefix such as ``smarter.apps.core.secret.models.Secret.save()`` identifies the origin of a message. Writing it by
hand is laborious, and the name becomes incorrect when code is renamed. The functions in this module derive it from the
call stack instead. For an inherited method, the name is that of the subclass on which the method was called.

:class:`~smarter.lib.logging.waffle_switched_logger.WaffleSwitchedLoggerWrapper` calls :func:`formatted_caller_name` for
each message, so ordinary code doesn't use this module directly.
"""

from types import FrameType
from typing import Optional

from smarter.common.helpers.console_helpers import SmarterFormattedText

SELF_PARAMETER_NAMES = ("self", "cls")
"""The parameter names by which :func:`runtime_class` recognizes the instance or class of a method."""


def runtime_class(frame: FrameType) -> Optional[type]:
    """
    Return the class on which the method of a stack frame was called.

    For a method inherited from a base class or mixin, this is the class of the instance, not the class that defines the
    method. The first parameter of the function must be named ``self`` or ``cls``, and the MRO of its class must include
    the class that defines the method. Other functions with a first parameter of that name, such as a bound Celery task,
    are therefore not mistaken for methods.

    :param frame: A frame of the call stack.
    :returns: The class, or None if the frame isn't that of a method.
    """
    code = frame.f_code
    if code.co_argcount == 0:
        return None
    first_parameter = code.co_varnames[0]
    if first_parameter not in SELF_PARAMETER_NAMES:
        return None
    defining_class_name = code.co_qualname.rpartition(".")[0]
    if not defining_class_name:
        return None
    instance_or_class = frame.f_locals.get(first_parameter)
    if instance_or_class is None:
        return None
    owner = instance_or_class
    if not isinstance(owner, type):
        owner = type(owner)
    for cls in owner.__mro__:
        if cls.__qualname__ == defining_class_name:
            return owner
    return None


def caller_name(frame: FrameType) -> str:
    """
    Return the dotted name of the function or method that a stack frame is executing.

    :param frame: A frame of the call stack, e.g. that of the caller of a logging method.
    :returns: The module and qualified name, followed by parentheses, e.g.
        ``smarter.apps.backoffice.llmtool.models.plugin_data_api.PluginDataApi.execute_request()``. A method is named
        after the class on which it was called (see :func:`runtime_class`). Module-level code is identified by the name
        of its module.
    """
    module = frame.f_globals.get("__name__", "")
    code = frame.f_code
    if code.co_name == "<module>":
        return module
    qualified_name = code.co_qualname
    owner = runtime_class(frame)
    if owner is not None:
        module = owner.__module__
        qualified_name = f"{owner.__qualname__}.{code.co_name}"
    return f"{module}.{qualified_name}()"


def prefixed_message(prefix: str, msg: object, has_args: bool) -> str:
    """
    Return a log message with a prefix.

    The prefix becomes part of the message, not one of its arguments, so that a message whose only argument is a
    mapping, for ``%(name)s`` placeholders, still works.

    :param prefix: The formatted prefix, e.g. from :func:`formatted_caller_name`.
    :param msg: The message, usually a string with %-style placeholders.
    :param has_args: Whether the message has arguments. If so, each ``%`` in the prefix is escaped, because the logging
        module formats the message with the ``%`` operator.
    :returns: The prefix, a space and the message.
    """
    text = str(msg)
    if has_args:
        prefix = prefix.replace("%", "%%")
    return f"{prefix} {text}"


def formatted_caller_name(frame: FrameType, prefix_format: Optional[str] = None) -> str:
    """
    Return the result of :func:`caller_name` with ANSI formatting.

    :param frame: A frame of the call stack.
    :param prefix_format: An ANSI format code of :class:`SmarterFormattedText`, e.g.
        ``SmarterFormattedText.BOLD_DARK_BLUE``, or None for :attr:`SmarterFormattedText.DEFAULT`.
    :returns: The formatted name.
    """
    name = caller_name(frame)
    if prefix_format is None:
        return SmarterFormattedText.text(name)
    return SmarterFormattedText.text(name, prefix_format)
