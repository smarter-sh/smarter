"""Functions that sort and compare dictionaries."""

from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


def recursive_sort_dict(d):
    """
    Return a copy of a dictionary with its keys sorted, including those of nested dictionaries.

    Dictionaries inside lists aren't sorted.

    .. code-block:: python

        recursive_sort_dict({"b": 2, "a": {"d": 4, "c": 3}})  # {"a": {"c": 3, "d": 4}, "b": 2}

    :param d: The dictionary.
    :returns: The sorted copy.
    """
    logger.debug("called")
    return {k: recursive_sort_dict(v) if isinstance(v, dict) else v for k, v in sorted(d.items())}


def dict_is_contained_in(dict1, dict2):
    """
    Return whether every key and value of a dictionary is also in another one, including nested dictionaries.

    Lists must be equal. To compare lists as subsets, use :func:`dict_is_subset`.

    .. code-block:: python

        dict_is_contained_in({"a": {"b": 1}}, {"a": {"b": 1, "c": 2}})  # True
        dict_is_contained_in({"a": [1]}, {"a": [1, 2]})                 # False

    :param dict1: The dictionary whose items are looked up.
    :param dict2: The dictionary that is searched.
    :returns: True if ``dict2`` contains ``dict1``.
    """
    logger.debug("called")
    for key, value in dict1.items():
        if key not in dict2:
            return False
        if isinstance(value, dict):
            if not dict_is_contained_in(value, dict2[key]):
                return False
        else:
            if dict2[key] != value:
                return False
    return True


def dict_is_subset(small, big) -> bool:
    """
    Return whether a dictionary or list is a subset of another one, including nested dictionaries and lists.

    The order of list items is ignored.

    .. code-block:: python

        big = {"name": "Alice", "roles": ["admin", "user"]}
        dict_is_subset({"roles": ["user"]}, big)   # True
        dict_is_subset({"roles": ["guest"]}, big)  # False

    :param small: The dictionary or list whose items are looked up.
    :param big: The dictionary or list that is searched.
    :returns: True if ``small`` is a subset of ``big``.
    """
    logger.debug("called")
    if isinstance(small, dict) and isinstance(big, dict):
        for k, v in small.items():
            if k not in big:
                return False
            if not dict_is_subset(v, big[k]):
                return False
        return True
    elif isinstance(small, list) and isinstance(big, list):
        # Check that all items in 'small' are in 'big' (order does NOT matter)
        for sv in small:
            if isinstance(sv, dict):
                if not any(dict_is_subset(sv, bv) for bv in big if isinstance(bv, dict)):
                    return False
            else:
                if sv not in big:
                    return False
        return True
    else:
        return small == big


__all__ = [
    "dict_is_contained_in",
    "dict_is_subset",
    "recursive_sort_dict",
]
