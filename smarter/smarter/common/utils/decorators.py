"""
Decorators that convert the keys of a function's return value to camel case or snake case.

They replace a conversion at the end of a function, and keep it from being forgotten if the function has several
``return`` statements. For example, brokers build a manifest from a Django model, whose fields are in snake case, and
return it in camel case:

.. code-block:: python

    @camel_case()
    def django_orm_to_manifest_dict(self):
        return {"system_role": self.llmclient.system_role}  # the caller receives {"systemRole": ...}

The parentheses are required, because the decorators accept an argument. :mod:`smarter.common.utils.conversion` performs
the conversion.
"""

from functools import wraps
from typing import Any, Callable, ParamSpec

from .conversion import to_camel_case, to_snake_case

P = ParamSpec("P")
"""The parameters of the decorated function, so that type checkers validate the arguments of calls to it."""


def snake_case(convert_values: bool = False):
    """
    Convert the names in a function's return value to snake case.

    :func:`~smarter.common.utils.conversion.to_snake_case` describes the conversion. A return value that is neither a
    string, a dictionary nor a list, such as None, isn't affected.

    :param convert_values: Whether to also convert strings among the values of dictionaries and the items of lists.
    :returns: The decorator.
    """

    def decorator(func: Callable[P, Any]) -> Callable[P, Any]:
        """
        Wrap a function so that the names in its return value are converted to snake case.

        :param func: The function.
        :returns: The wrapped function.
        """

        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> Any:
            """
            Call the function, and convert the names in its return value.

            :param args: The function's positional arguments.
            :param kwargs: Its keyword arguments.
            :returns: The converted return value.
            """

            function_return = func(*args, **kwargs)
            converted_return = to_snake_case(function_return, convert_values=convert_values)
            return converted_return

        return wrapper

    return decorator


def camel_case(convert_values: bool = False):
    """
    Convert the names in a function's return value to camel case.

    :func:`~smarter.common.utils.conversion.to_camel_case` describes the conversion. A return value that is neither a
    string, a dictionary nor a list, such as None, isn't affected.

    :param convert_values: Whether to also convert strings among the values of dictionaries and the items of lists.
    :returns: The decorator.
    """

    def decorator(func: Callable[P, Any]) -> Callable[P, Any]:
        """
        Wrap a function so that the names in its return value are converted to camel case.

        :param func: The function.
        :returns: The wrapped function.
        """

        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> Any:
            """
            Call the function, and convert the names in its return value.

            :param args: The function's positional arguments.
            :param kwargs: Its keyword arguments.
            :returns: The converted return value.
            """

            function_return = func(*args, **kwargs)
            converted_return = to_camel_case(function_return, convert_values=convert_values)
            return converted_return

        return wrapper

    return decorator


__all__ = ["snake_case", "camel_case"]
