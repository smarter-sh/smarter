"""Test the contract of the API key manager's API, :mod:`smarter.apps.core.drf.api.web.contract`."""

import io

from django.core.management import call_command

from smarter.apps.core.drf.api.web.contract import (
    SCHEMA_PATH,
    ApiKeyCreateRequest,
    ApiKeyItem,
    contract_schema,
    contract_schema_json,
)
from smarter.lib import json
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestApiKeysContract(SmarterTestBase):
    """
    Test the JSON of the API key manager's models, and that the committed JSON Schema matches them.

    The web console is built in another repository, and generates its TypeScript types from the committed schema. A
    model that changes without a new export of the schema must therefore fail here. Responses are camelCase, and
    requests may be camelCase or snake_case.

    The tests use the models directly, without a request. :meth:`test_export_command` writes the schema file itself, so
    it updates one that is out of date.
    """

    def test_schema_is_current(self):
        """The committed schema is the same as the one that the models generate."""
        self.assertEqual(
            json.loads(SCHEMA_PATH.read_text(encoding="utf-8")),
            contract_schema(),
            "api-keys.schema.json is out of date. Run `make api-keys-contract`, and commit it.",
        )
        self.assertEqual(contract_schema_json(), SCHEMA_PATH.read_text(encoding="utf-8"))

    def test_schema_definitions(self):
        """The schema defines the responses and the requests, and a response's fields are required."""
        definitions = contract_schema()["$defs"]
        for name in ("ApiKeyList", "ApiKeyItem", "ApiKeyCreated", "ApiKeyUsage", "ApiKeyBudget", "ApiKeyCreateRequest"):
            self.assertIn(name, definitions)
        item = definitions["ApiKeyItem"]
        self.assertIn("expiresAt", item["required"])
        self.assertFalse(item["additionalProperties"])

    def test_json_is_camel_case(self):
        """Responses are camelCase, and requests may be camelCase or snake_case."""
        self.assertIn("lastUsedAt", ApiKeyItem.model_json_schema(mode="serialization")["properties"])
        self.assertEqual(ApiKeyCreateRequest.model_validate({"name": "x", "expiresInDays": 7}).expires_in_days, 7)
        self.assertEqual(ApiKeyCreateRequest.model_validate({"name": "x", "expires_in_days": 7}).expires_in_days, 7)

    def test_export_command(self):
        """The export command writes the schema and prints its path."""
        output = io.StringIO()
        call_command("export_api_keys_schema", stdout=output)
        self.assertIn("api-keys.schema.json", output.getvalue())
