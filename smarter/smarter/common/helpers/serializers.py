"""Serialization of values that contain datetimes as JSON."""

import datetime

from smarter.lib import json
from smarter.lib.typing import SmarterDictType

__all__ = ["dumps", "serialize_python_dict"]


def datetime_handler(x):
    """
    Serialize a datetime, as the ``default`` function of :func:`json.dumps`.

    :param x: The value.
    :returns: The datetime in ISO 8601 format.
    :raises TypeError: If the value isn't a datetime.
    """
    if isinstance(x, datetime.datetime):
        return x.isoformat()
    raise TypeError("Unknown type")


def dumps(data):
    """
    Serialize a value as JSON, with datetimes in ISO 8601 format.

    :param data: The value.
    :returns: The JSON text.
    """
    return json.dumps(data, default=datetime_handler)


def serialize_python_dict(data: SmarterDictType) -> SmarterDictType:
    """
    Return a copy of a dictionary that contains only JSON types, with datetimes in ISO 8601 format.

    :param data: The dictionary.
    :returns: The copy.
    """
    retval_str = dumps(data)
    return json.loads(retval_str)
