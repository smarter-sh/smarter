"""Decorators for converting function return values between camelCase and snake_case."""

from functools import wraps
from typing import Any, Callable, ParamSpec

from .conversion import to_camel_case, to_snake_case

P = ParamSpec("P")
"""The parameters of the decorated function, which its wrapper keeps, so that type checkers check its calls."""


def snake_case(convert_values: bool = False):
    """Decorator to convert the return value of a function from camelCase to snake_case."""

    def decorator(func: Callable[P, Any]) -> Callable[P, Any]:

        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> Any:

            function_return = func(*args, **kwargs)
            converted_return = to_snake_case(function_return, convert_values=convert_values)
            return converted_return

        return wrapper

    return decorator


def camel_case(convert_values: bool = False):
    """Decorator to convert the return value of a function from snake_case to camelCase."""

    def decorator(func: Callable[P, Any]) -> Callable[P, Any]:

        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> Any:

            function_return = func(*args, **kwargs)
            converted_return = to_camel_case(function_return, convert_values=convert_values)
            return converted_return

        return wrapper

    return decorator


__all__ = ["snake_case", "camel_case"]
