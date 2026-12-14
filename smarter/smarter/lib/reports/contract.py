"""
What every usage report's contract shares: its base model, and the types of its query and scope.

It imports nothing of Django, so that a contract can be exported, and its JSON Schema generated, from it alone.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from smarter.lib.typing import SmarterDictType

Granularity = Literal["day", "week", "month", "year"]
"""The length of a report's periods.

A week starts on Monday.
"""

NO_API_KEY = "none"
"""The apiKey filter of the requests that no Smarter API key sent, e.g. from the web console."""

UsageScope = Literal["all", "account", "own"]
"""Whose records a user may see: everyone's (a superuser), their account's (an account administrator), or their own."""


class UsageReportModel(BaseModel):
    """The base class of a usage report contract's models: camelCase JSON, and no fields that a model doesn't define."""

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
        """The model as the api returns it."""
        return self.model_dump(mode="json")


__all__ = ["NO_API_KEY", "Granularity", "UsageReportModel", "UsageScope"]
