"""The base class of the Pydantic models that define App Builder's web console and CLI APIs."""

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from smarter.lib.typing import SmarterDictType


class AppBuilderModel(BaseModel):
    """Base class of the API contract models, which serializes to camelCase JSON and rejects undefined fields."""

    model_config = ConfigDict(
        extra="forbid",
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
        # a response always includes every field, so fields with defaults are also marked as required in the schema, and
        # hence in the TypeScript types that are generated from it.
        json_schema_serialization_defaults_required=True,
    )

    def to_json(self) -> SmarterDictType:
        """Return the model as a JSON-serializable dictionary with camelCase keys, as the API returns it."""
        return self.model_dump(mode="json")


__all__ = ["AppBuilderModel"]
