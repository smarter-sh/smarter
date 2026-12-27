"""Decorators that convert a function's return value to snake case or camel case."""

from functools import wraps
from typing import Any, Callable, ParamSpec

from .conversion import to_camel_case, to_snake_case

P = ParamSpec("P")
"""The parameters of the decorated function, which its wrapper preserves for type checkers."""


def snake_case(convert_values: bool = False):
    """
    Convert the return value of a function to snake case.

    See :func:`~smarter.common.utils.conversion.to_snake_case`.

    :param convert_values: Whether to also convert the string values of dictionaries and lists.
    :returns: The decorator.
    """

    def decorator(func: Callable[P, Any]) -> Callable[P, Any]:

        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> Any:

            function_return = func(*args, **kwargs)
            converted_return = to_snake_case(function_return, convert_values=convert_values)
            return converted_return

        return wrapper

    return decorator


def camel_case(convert_values: bool = False):
    """
    Convert the return value of a function to camel case.

    See :func:`~smarter.common.utils.conversion.to_camel_case`.

    :param convert_values: Whether to also convert the string values of dictionaries and lists.
    :returns: The decorator.
    """

    def decorator(func: Callable[P, Any]) -> Callable[P, Any]:

        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> Any:

            function_return = func(*args, **kwargs)
            converted_return = to_camel_case(function_return, convert_values=convert_values)
            return converted_return

        return wrapper

    return decorator


__all__ = ["snake_case", "camel_case"]
