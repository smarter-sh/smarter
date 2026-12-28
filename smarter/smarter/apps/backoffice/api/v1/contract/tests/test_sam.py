"""Test :mod:`smarter.apps.backoffice.api.v1.contract.sam`, the SAM JSON Schemas."""

import glob
import os
import re
import tempfile
from http import HTTPStatus
from typing import Iterator
from unittest import mock

from django.http import JsonResponse
from jsonschema import Draft202012Validator

from smarter.apps.backoffice.api.v1.cli.tests.base_class import ApiV1CliTestBase
from smarter.apps.backoffice.api.v1.contract.const import (
    SAM_EXAMPLE_SUFFIX,
    SAM_SCHEMA_DIR,
    SAM_SCHEMA_SUFFIX,
)
from smarter.apps.backoffice.api.v1.contract.sam import (
    sam_example,
    sam_example_json,
    sam_example_path,
    sam_models,
    sam_schema,
    sam_schema_json,
    sam_schema_path,
    write_sam_schemas,
)
from smarter.apps.core.journal.enum import SmarterJournalApiResponseKeys
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.lib import json
from smarter.lib.typing import SmarterDictType

from .mixins import REGENERATE, SKILL

FIX_EXAMPLE = (
    "The example manifest is not valid under its kind's schema. To fix it, change the broker's "
    "example_manifest() so that it is valid (or, if the example is right, the SAM model), then run "
    f"`make api-contract` and commit the changed sam/ files. See 'Rules for example manifests' in {SKILL}."
)
"""What to do when a kind's example manifest is not valid under its schema."""

FIELD_PATH = re.compile(
    r"^\w+(\.\w+)*\[\w+(\[\w+\])?\]|^(\w+\.)?[Ss]pec\.\w+|^\w+\.(metadata|spec|status)\b|\{class_identifier\}"
)
"""A description that starts with the field's path or type, e.g. ``Account.spec.config.city[str].

The city.``
"""

FILLER = re.compile(r"Smarter API .*(Manifest|class)")
"""A docstring that names the class and doesn't say what it is, e.g. ``Smarter API Guardrail Manifest - Spec class.``."""

FIX_DESCRIPTION = (
    "Say what the field or the section is, in a full sentence. The schema already gives its path, type and whether it "
    "is required. See 'Field descriptions' in the skill smarter-sam-resource."
)
"""What to do when a description says nothing."""


def described(schema: SmarterDictType) -> Iterator[tuple[str, str]]:
    """
    Yield the description of every model and field in a kind's JSON Schema.

    Pydantic leaves out a field's description when it is the same as that of the field's model, and has a model of its
    own, ``JsonValue``, without one. Neither is yielded.

    :param schema: The JSON Schema of one kind.
    :returns: The name of each model or field, and its description, which is empty if it has none.
    """
    models = dict(schema.get("$defs", {}))
    models[schema["title"]] = schema
    models.pop("JsonValue", None)
    for model_name, model in models.items():
        yield model_name, model.get("description", "")
        for field_name, field in model.get("properties", {}).items():
            description = field.get("description", "")
            if description or "$ref" not in field:
                yield f"{model_name}.{field_name}", description


class TestSamSchemas(ApiV1CliTestBase):
    """Test the committed SAM JSON Schemas against the models, and against the cli's responses."""

    def setUp(self):
        """Lift the anonymous rate limit, because these tests ask for every kind's example within one minute."""
        super().setUp()
        self.enterContext(
            mock.patch("smarter.lib.django.throttling.SmarterAnonRateThrottle.allow_request", return_value=True)
        )

    def test_every_kind_has_a_model(self):
        self.assertEqual(
            sorted(sam_models()),
            sorted(SAMKinds.all()),
            "Every kind in SAMKinds must have a broker in Brokers._brokers, and every broker a kind. "
            "Register the missing one (see the skill smarter-sam-resource), then run `make api-contract`.",
        )

    def test_committed_schemas_are_up_to_date(self):
        """The committed sam/<Kind>.schema.json files must be regenerated when a SAM model changes."""
        committed = sorted(
            path[: -len(SAM_SCHEMA_SUFFIX)] for path in os.listdir(SAM_SCHEMA_DIR) if path.endswith(SAM_SCHEMA_SUFFIX)
        )
        self.assertEqual(
            committed, sorted(sam_models()), f"The committed sam/ files don't match the registered kinds. {REGENERATE}"
        )
        for kind in sam_models():
            with self.subTest(kind=kind):
                with open(sam_schema_path(kind), encoding="utf-8") as file:
                    self.assertEqual(
                        file.read(),
                        sam_schema_json(kind),
                        f"sam/{kind}.schema.json is out of date. {REGENERATE}",
                    )

    def test_committed_examples_are_up_to_date(self):
        """The committed sam/<Kind>.example.json files must be regenerated when an example manifest changes."""
        committed = sorted(
            path[: -len(SAM_EXAMPLE_SUFFIX)] for path in os.listdir(SAM_SCHEMA_DIR) if path.endswith(SAM_EXAMPLE_SUFFIX)
        )
        self.assertEqual(
            committed, sorted(sam_models()), f"The committed sam/ files don't match the registered kinds. {REGENERATE}"
        )
        for kind in sam_models():
            with self.subTest(kind=kind):
                with open(sam_example_path(kind), encoding="utf-8") as file:
                    self.assertEqual(
                        file.read(),
                        sam_example_json(kind),
                        f"sam/{kind}.example.json is out of date. {REGENERATE}",
                    )

    def test_committed_examples_are_valid(self):
        """Each committed example is valid under its kind's committed schema, as the SDKs use them."""
        for kind in sam_models():
            with self.subTest(kind=kind):
                with open(sam_schema_path(kind), encoding="utf-8") as file:
                    schema = json.load(file)
                with open(sam_example_path(kind), encoding="utf-8") as file:
                    example = json.load(file)
                self.assertNotIn("status", example, f"sam/{kind}.example.json has a status. {REGENERATE}")
                errors = [error.message for error in Draft202012Validator(schema).iter_errors(example)]
                self.assertEqual(errors, [], f"sam/{kind}.example.json: {FIX_EXAMPLE}")

    def test_example_without_a_manifest(self):
        response = JsonResponse({"error": "broken"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
        with mock.patch(
            "smarter.apps.backoffice.api.v1.cli.views.manifest.ApiV1CliManifestApiView.as_view",
            return_value=lambda request, kind: response,
        ):
            with self.assertRaises(ValueError):
                sam_example("Guardrail")

    def test_schemas_are_valid_json_schemas(self):
        for kind in sam_models():
            with self.subTest(kind=kind):
                Draft202012Validator.check_schema(sam_schema(kind))

    def test_descriptions_say_what_the_field_is(self):
        """The SDKs and the web console show these descriptions, so none is a path, a class name, or missing."""
        for kind in sam_models():
            for name, description in described(sam_schema(kind)):
                with self.subTest(kind=kind, name=name):
                    self.assertNotEqual(description, "", FIX_DESCRIPTION)
                    self.assertNotRegex(description, FIELD_PATH, FIX_DESCRIPTION)
                    self.assertNotRegex(description, FILLER, FIX_DESCRIPTION)

    def test_schemas_link_to_the_documentation(self):
        """Each kind's schema has the url of its page, from smarter-types."""
        for kind in sam_models():
            with self.subTest(kind=kind):
                self.assertEqual(sam_schema(kind)["externalDocs"]["url"], SAMKinds(kind).docs_url)

    def test_schemas_are_the_cli_json_schemas(self):
        """A committed schema is exactly the data of the cli's json-schema response."""
        for kind in sam_models():
            with self.subTest(kind=kind):
                response, status = self.get_response(path=f"/api/v1/cli/json-schema/{kind}/")
                self.assertEqual(status, HTTPStatus.OK, response)
                self.assertEqual(response[SmarterJournalApiResponseKeys.DATA], sam_schema(kind))

    def test_example_manifests_are_valid(self):
        """Each kind's example manifest, from the cli, is valid under the kind's schema."""
        for kind in sam_models():
            with self.subTest(kind=kind):
                response, status = self.get_response(path=f"/api/v1/cli/example-manifest/{kind}/")
                self.assertEqual(status, HTTPStatus.OK, response)
                errors = [
                    error.message
                    for error in Draft202012Validator(sam_schema(kind)).iter_errors(
                        response[SmarterJournalApiResponseKeys.DATA]
                    )
                ]
                self.assertEqual(errors, [], f"{kind}: {FIX_EXAMPLE}")

    def test_write_sam_schemas_removes_stale_schemas(self):
        with tempfile.TemporaryDirectory() as directory:
            stale = os.path.join(directory, f"Removed{SAM_SCHEMA_SUFFIX}")
            with open(stale, "w", encoding="utf-8") as file:
                file.write("{}")
            stale_example = os.path.join(directory, f"Removed{SAM_EXAMPLE_SUFFIX}")
            with open(stale_example, "w", encoding="utf-8") as file:
                file.write("{}")
            paths = write_sam_schemas(directory)
            self.assertFalse(os.path.exists(stale))
            self.assertFalse(os.path.exists(stale_example))
            self.assertEqual(sorted(paths), sorted(glob.glob(os.path.join(directory, "*.json"))))
            self.assertEqual(len(paths), 2 * len(sam_models()))
            with open(sam_schema_path("Guardrail", directory), encoding="utf-8") as file:
                self.assertEqual(json.load(file), sam_schema("Guardrail"))
            with open(sam_example_path("Guardrail", directory), encoding="utf-8") as file:
                self.assertEqual(json.load(file), sam_example("Guardrail"))

    def test_unknown_kind(self):
        with self.assertRaises(KeyError):
            sam_schema("NotAKind")
        with self.assertRaises(KeyError):
            sam_example("NotAKind")
