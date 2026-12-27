"""
The base model and common types of the usage reports' api contracts.

The module doesn't depend on Django, so that the JSON Schemas can be generated without it.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from smarter.lib.typing import SmarterDictType

Granularity = Literal["day", "week", "month", "year"]
"""
The length of the periods of a report.

Weeks begin on Monday.
"""

NO_API_KEY = "none"
"""The value of the ``apiKey`` filter that selects requests without a Smarter API key, e.g. from the web console."""

UsageScope = Literal["all", "account", "own"]
"""
The records that a user may view.

``all`` applies to superusers, ``account`` to administrators of an account, and ``own`` to all other users.
"""


class UsageReportModel(BaseModel):
    """Base model of the usage reports' contracts, with camelCase keys and without additional fields."""

    model_config = ConfigDict(
        extra="forbid",
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
        # a response always has every field, so the schema, and the TypeScript types generated
        # from it, mark the fields that have defaults as required too.
        json_schema_serialization_defaults_required=True,
    )

    def to_json(self) -> SmarterDictType:
        """Return the model as the JSON data of an api response."""
        return self.model_dump(mode="json")


__all__ = ["NO_API_KEY", "Granularity", "UsageReportModel", "UsageScope"]
