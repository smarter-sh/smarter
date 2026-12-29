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
    """
    The base class of every model in App Builder's API contracts, which defines how the models convert to and from JSON.

    - **Names**: Python uses ``session_key``, and the JSON uses ``sessionKey``. Input is accepted under either name.
    - **Undefined fields**: a request with a field that the model does not define is invalid, so that a client learns of
      a misspelled name.
    - **Complete responses**: a response contains every field, including those that have their default value. The JSON
      Schema therefore marks all of them as required.

    A subclass only declares its fields. Pydantic adds the subclass's docstring to the JSON Schema that API clients
    read. Views call :meth:`to_json` to obtain the body of a response.
    """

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
        """
        Return the model as a JSON-serializable dictionary with camelCase keys, as the API returns it.

        :returns: The model's fields, with JSON values.
        """
        return self.model_dump(mode="json")


__all__ = ["AppBuilderModel"]
