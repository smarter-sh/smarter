"""
The base class and the common types of the data that the usage reports return to the web console.

The reports are written in Python and displayed by a React app in another repository. Both sides must agree on the names
and types of the fields. The models that inherit from :class:`UsageReportModel` define them once. A JSON Schema is
generated from the models, and TypeScript types from the schema.

The module doesn't depend on Django, so that the schemas can be generated without it.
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
        """
        Return the model as the JSON data of an api response.

        :returns: A dict with camelCase keys, whose values are JSON types. Dates, for example, are strings.
        """
        return self.model_dump(mode="json")


__all__ = ["NO_API_KEY", "Granularity", "UsageReportModel", "UsageScope"]
