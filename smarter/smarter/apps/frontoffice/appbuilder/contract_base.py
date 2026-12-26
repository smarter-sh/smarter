"""
The base of App Builder's API contracts: what every request and response has in common.

App Builder exchanges JSON with the web console, with the Smarter CLI and with the clients of its public API. Pydantic
models define each of these contracts, and every model is a subclass of :class:`AppBuilderModel`, so that all of the
contracts follow the same rules. ``contract_base.py`` imports nothing else from App Builder, so any of its modules can
import it without a circular import.
"""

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
