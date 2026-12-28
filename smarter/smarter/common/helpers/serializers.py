"""
Conversion of dictionaries that contain datetimes to JSON.

The standard ``json.dumps()`` raises a ``TypeError`` for a :class:`~datetime.datetime`, and the rows of Django models
almost always contain some. The functions in this module convert them to ISO 8601 text. For other types, such as
Pydantic models, decimals and UUIDs, use :class:`smarter.lib.json.SmarterJSONEncoder`.
"""

import datetime

from smarter.lib import json
from smarter.lib.typing import SmarterDictType

__all__ = ["dumps", "serialize_python_dict"]


def datetime_handler(x):
    """
    Convert a datetime for ``json.dumps()``, which calls this function for each value that it can't serialize itself.

    :param x: The value.
    :returns: The datetime in ISO 8601 format, e.g. ``2026-01-05T09:30:00``.
    :raises TypeError: If the value isn't a datetime.
    """
    if isinstance(x, datetime.datetime):
        return x.isoformat()
    raise TypeError("Unknown type")


def dumps(data):
    r"""
    Serialize a value that can contain datetimes as JSON, indented for reading.

    .. code-block:: python

        dumps({"created": datetime.datetime(2026, 1, 5, 9, 30)})  # '{\n  "created": "2026-01-05T09:30:00"\n}'

    :param data: The value, e.g. a dictionary.
    :returns: The JSON text.
    :raises TypeError: If the value contains another type that JSON doesn't support.
    """
    return json.dumps(data, default=datetime_handler)


def serialize_python_dict(data: SmarterDictType) -> SmarterDictType:
    """
    Return a copy of a dictionary in which each datetime is replaced with ISO 8601 text.

    Use it for a value that must be stored in a ``JSONField``, or sent to a Celery task.

    .. code-block:: python

        serialize_python_dict({"created": datetime.datetime(2026, 1, 5, 9, 30)})  # {"created": "2026-01-05T09:30:00"}

    :param data: The dictionary, which isn't modified.
    :returns: The copy, which contains only types that JSON supports. Tuples become lists, and keys become strings.
    :raises TypeError: If the dictionary contains another type that JSON doesn't support.
    """
    retval_str = dumps(data)
    return json.loads(retval_str)
