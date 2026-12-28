"""
Type aliases that are used throughout the Smarter platform.

A type expression that occurs frequently is defined here once, with the prefix ``Smarter`` and the suffix ``Type``, e.g.
:data:`SmarterDictType`. Combine the aliases as needed, e.g. ``Optional[SmarterDictType]`` or ``list[SmarterDictType]``.

:data:`SmarterDictType` is intended for mappings with arbitrary values. For structured JSON, define a Pydantic model
(ADR-031).

The module also provides :func:`required`, which narrows an Optional value to its non-None type.
"""

from typing import Any, Optional, TypeAlias, TypeVar

SmarterDictType: TypeAlias = dict[str, Any]
"""A dict with string keys and arbitrary values, e.g. keyword arguments, or JSON without a fixed structure."""

_T = TypeVar("_T")


def required(value: Optional[_T], name: str) -> _T:
    """
    Return a value whose type is Optional, but which can't be None in the given context.

    Examples are ``created_at`` of a saved object, a nullable field that Django sets on creation, and ``account_number``
    of an existing account:

    .. code-block:: python

        status = SAMGuardrailStatus(
            accountNumber=required(self.account.account_number, "account.account_number"),
            created=required(guardrail.created_at, "guardrail.created_at"),
        )

    :param value: The value.
    :param name: The name of the value, for the error message.
    :returns: The value.
    :raises ValueError: If the value is None.
    """
    if value is None:
        raise ValueError(f"{name} is None")
    return value


__all__ = ["SmarterDictType", "required"]
