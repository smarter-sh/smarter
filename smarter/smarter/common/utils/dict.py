"""
Sort dictionaries, and determine whether one contains another.

:func:`recursive_sort_dict` makes output with many keys readable and comparable, such as the settings of the platform.

The other two functions check whether a large dictionary contains the expected items, regardless of what else it
contains. They differ in how they treat lists:

- :func:`dict_is_contained_in` requires that a list is identical.
- :func:`dict_is_subset` accepts a list that has additional items, or a different order.
"""

from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


def recursive_sort_dict(d):
    """
    Sort a dictionary by key, at every level.

    .. code-block:: python

        recursive_sort_dict({"b": 2, "a": {"d": 4, "c": 3}})
        # {"a": {"c": 3, "d": 4}, "b": 2}

    :param d: The dictionary. Its keys must be comparable with each other, e.g. all strings.
    :returns: A sorted copy. Lists, and any dictionaries that they contain, keep their order.
    :raises TypeError: If the keys can't be compared, e.g. strings and integers.
    """
    logger.debug("called")
    return {k: recursive_sort_dict(v) if isinstance(v, dict) else v for k, v in sorted(d.items())}


def dict_is_contained_in(dict1, dict2):
    """
    Return whether a dictionary contains all items of another one.

    Nested dictionaries are compared in the same way. All other values, including lists, must be equal.

    .. code-block:: python

        account = {"name": "jane", "address": {"city": "Vancouver", "country": "Canada"}, "roles": ["admin", "user"]}

        dict_is_contained_in({"address": {"city": "Vancouver"}}, account)  # True
        dict_is_contained_in({"roles": ["admin"]}, account)                # False: the lists differ

    :param dict1: The items to look for.
    :param dict2: The dictionary to search.
    :returns: True if ``dict2`` contains every item of ``dict1``.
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
    Return whether a dictionary or list contains all items of another one, regardless of the order of lists.

    Nested dictionaries and lists are compared in the same way. A dictionary in a list matches if any dictionary in the
    other list contains its items.

    .. code-block:: python

        account = {"name": "jane", "roles": ["admin", "user"], "keys": [{"id": 1, "active": True}]}

        dict_is_subset({"roles": ["user"]}, account)     # True
        dict_is_subset({"keys": [{"id": 1}]}, account)   # True
        dict_is_subset({"roles": ["guest"]}, account)    # False

    :param small: The items to look for.
    :param big: The dictionary or list to search.
    :returns: True if ``big`` contains every item of ``small``. Two values that are neither dictionaries nor lists must
        be equal.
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
