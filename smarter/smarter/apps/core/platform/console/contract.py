"""
The base class of the web console's api contracts: the session's, and the account api's.

Each contract is a set of Pydantic models whose JSON is camelCase, from which the console generates its TypeScript
types.
"""

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from smarter.lib.typing import SmarterDictType


class ConsoleSessionModel(BaseModel):
    """The base class of the contract's models: camelCase JSON, and no fields that a model doesn't define."""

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
        """The model as the view sends it."""
        return self.model_dump(mode="json")
