"""
Utilities for model instances and the dictionaries from which they are updated.

- :func:`dict_key_cleaner` normalizes a key.
- :func:`dict_keys_to_list` lists the keys of a nested dictionary.
- :func:`list_of_dicts_to_list` and :func:`list_of_dicts_to_dict` convert a list of dictionaries that have the same key.
- :func:`assign_changed_fields` and :func:`tags_changed` compare a model instance with new values.
- :func:`assign_editable_fields` sets the fields of a model instance from a request's body.
"""

from typing import Iterable, Optional

from django.db import models

from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__)
cache_prefix = f"{__name__}."


def dict_key_cleaner(key: str) -> str:
    r"""
    Remove line breaks and tabs from a key, and replace spaces with underscores.

    :param key: The key.
    :returns: The normalized key.

    **Example:**

    .. code-block:: python

        dict_key_cleaner("my key\\nwith\\tspaces")
        # returns: 'my_keywithspaces'
    """
    cleaned = str(key)
    cleaned = cleaned.replace("\n", "")
    cleaned = cleaned.replace("\r", "")
    cleaned = cleaned.replace("\t", "")
    cleaned = cleaned.replace(" ", "_")
    return cleaned


def dict_keys_to_list(data: SmarterDictType, keys: Optional[list[str]] = None) -> list[str]:
    """
    Return all keys of a dictionary and its nested dictionaries, in depth-first order.

    :param data: The dictionary.
    :param keys: The list to which the keys are appended, for recursive calls.
    :returns: The keys.

    **Example:**

    .. code-block:: python

        data = {
            "a": 1,
            "b": {"c": 2, "d": {"e": 3}}
        }
        dict_keys_to_list(data)
        # returns: ['a', 'b', 'c', 'd', 'e']
    """
    if keys is None:
        keys = []
    for key, value in data.items():
        keys.append(key)
        if isinstance(value, dict):
            dict_keys_to_list(value, keys)
    return keys


def list_of_dicts_to_list(data: list[SmarterDictType]) -> Optional[list[str]]:
    """
    Convert a list of dictionaries to a list of values, normalized with :func:`dict_key_cleaner`.

    The values are those of the first key of the first dictionary. Dictionaries without that key are skipped. Each
    conversion is logged as a warning.

    :param data: The dictionaries.
    :returns: The normalized values, or None if the list is empty or its first item isn't a dictionary.

    **Example:**

    .. code-block:: python

        data = [{"name": "Alice"}, {"name": "Bob"}]
        list_of_dicts_to_list(data)
        # returns: ['Alice', 'Bob']
    """
    if not data or not isinstance(data[0], dict):
        return None
    logger.warning("converting a list of dicts to a list of their values")
    retval = []
    key = next(iter(data[0]))
    for d in data:
        if key in d:
            cleaned_key = dict_key_cleaner(d[key])
            retval.append(cleaned_key)
    return retval


def list_of_dicts_to_dict(data: list[SmarterDictType]) -> Optional[SmarterDictType]:
    """
    Convert a list of dictionaries to a single dictionary, which maps normalized values to the original ones.

    The values are those of the first key of the first dictionary, normalized with :func:`dict_key_cleaner`.
    Dictionaries without that key are skipped.

    :param data: The dictionaries.
    :returns: The dictionary, or None if the list is empty or its first item isn't a dictionary.

    **Example:**

    .. code-block:: python

        data = [{"name": "Alice"}, {"name": "Bob"}]
        list_of_dicts_to_dict(data)
        # returns: {'Alice': 'Alice', 'Bob': 'Bob'}
    """
    if not data or not isinstance(data[0], dict):
        return None
    retval = {}
    key = next(iter(data[0]))
    for d in data:
        if key in d:
            cleaned_key = dict_key_cleaner(d[key])
            retval[cleaned_key] = d[key]
    return retval


def assign_changed_fields(instance: models.Model, data: SmarterDictType) -> list[str]:
    """
    Assign new values to the fields of a model instance, and return the names of the fields that changed.

    The instance isn't saved. The caller should save it only if the result isn't empty. Each deployment applies the
    built-in manifests again, and saving an unchanged instance would update its ``updated_at`` field, send the
    ``post_save`` signal and invalidate caches unnecessarily. Values of different types that don't compare as equal are
    treated as changed.

    :param instance: The model instance.
    :param data: The new values, keyed by field name, e.g. from ``manifest_to_django_orm()`` of a broker.
    :returns: The names of the changed fields.
    """
    changed: list[str] = []
    for key, value in data.items():
        if getattr(instance, key, None) != value:
            setattr(instance, key, value)
            changed.append(key)
    return changed


def assign_editable_fields(instance: models.Model, data: SmarterDictType) -> None:
    """
    Set a model instance's fields to the values in a request body.

    Only the model's editable fields are set, by their name or, for a foreign key, by their column too, e.g.
    ``vectorstore_id``. Any other key is ignored, including the primary key, so a request can't set the attributes and
    methods of the instance.

    :param instance: The model instance, which is neither validated nor saved.
    :param data: The values, keyed by field name.
    """
    editable = set()
    for field in instance._meta.concrete_fields:
        if field.editable and not field.primary_key:
            editable.add(field.name)
            editable.add(field.attname)
    for key, value in data.items():
        if key in editable:
            setattr(instance, key, value)


def tags_changed(instance: models.Model, tags: Optional[Iterable[str]]) -> bool:
    """
    Return whether the tags of a model instance differ from the given tags.

    :param instance: The model instance, which must have a ``TaggableManager`` named ``tags``.
    :param tags: The new tags, e.g. ``metadata.tags`` of a manifest.
    :returns: True if the tags differ, or the instance hasn't been saved.
    """
    if instance.pk is None:
        return True
    current_tags = set(instance.tags.names())  # type: ignore[attr-defined]
    new_tags = set(tags or [])
    changed = current_tags != new_tags
    return changed
