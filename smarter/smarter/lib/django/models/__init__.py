"""
The base class of the platform's Django models, and functions that compare and change model instances.

- :class:`TimestampedModel` provides timestamps, validation, identifiers for URLs, and cached lookups. Every model of
  the platform should inherit from it, directly or through
  :class:`~smarter.apps.core.account.models.MetaDataWithOwnershipModel`, the base class of the resources that a manifest
  describes.
- :func:`assign_changed_fields` and :func:`tags_changed` determine what applying a manifest changes, so that an
  unchanged resource isn't saved.
- :func:`assign_editable_fields` sets the fields of an instance from the body of a REST request.
- :func:`dict_keys_to_list`, :func:`list_of_dicts_to_dict` and :func:`list_of_dicts_to_list` convert the data of
  ``JSONField`` columns.
"""

from .timestamped_model import TimestampedModel
from .utils import (
    assign_changed_fields,
    assign_editable_fields,
    dict_keys_to_list,
    list_of_dicts_to_dict,
    list_of_dicts_to_list,
    tags_changed,
)

__all__ = [
    "TimestampedModel",
    "assign_changed_fields",
    "assign_editable_fields",
    "dict_keys_to_list",
    "list_of_dicts_to_dict",
    "list_of_dicts_to_list",
    "tags_changed",
]
