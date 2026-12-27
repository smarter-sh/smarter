"""
The base class of the models that define the JSON between the web console and Django.

The web console is written in TypeScript, and the server in Python. If one of them renamed a field, the other would
break without a warning. Both therefore take their types from the same Pydantic models: Django builds and validates the
JSON with them, and the console generates its TypeScript types from their schema.

:class:`ConsoleSessionModel` gives these models one style. The models are in
:mod:`smarter.apps.backoffice.console.session.contract`, which describes the signed-in user's session, and in
:mod:`smarter.apps.core.account.api.web.contract`, which describes signing in and the pages about users and accounts.
"""

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from smarter.lib.typing import SmarterDictType


class ConsoleSessionModel(BaseModel):
    """
    The common rules of the JSON that the Smarter web console exchanges with the server.

    Every request and response of the web console's session and account API is a model that extends this one, so a
    developer who knows one of them knows the format of all:

    - **Names are camelCase.** The field ``is_authenticated`` is ``isAuthenticated`` in JSON.
    - **Unknown fields are refused.** A request with a misspelled field is an error, rather than a value that is
      silently ignored.
    - **A response always has every field.** A field without a value is ``null`` or its default, and is never left out.
      Generated types can therefore mark every field of a response as required.

    The class has no fields of its own.
    """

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
        Return the model as the JSON data that a view sends, with camelCase keys.

        :returns: The model's fields, converted to plain JSON values.
        """
        return self.model_dump(mode="json")
