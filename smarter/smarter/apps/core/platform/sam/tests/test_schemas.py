"""Test the JSON Schema of a kind's manifest, and its link to the kind's documentation."""

from pydantic import BaseModel

from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.core.platform.sam.schemas import (
    external_docs,
    kind_annotations,
    manifest_schema,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


class Manifest(BaseModel):
    """
    A stand-in for a kind's SAM model, with which the test builds a schema.

    The test needs only a Pydantic model whose schema it can predict, not a real kind's.
    """

    kind: str


class TestManifestSchema(SmarterTestBase):
    """
    Test that a manifest's JSON Schema is its model's own schema, with a link to the kind's documentation.

    ``external_docs()`` builds the link from the kind's ``docs_url``, for a SAMKinds member or its value, and
    ``manifest_schema()`` adds it to the schema of the module's :class:`Manifest`.
    """

    def test_external_docs(self):
        """The link is the kind's docs_url, for a member or its value."""
        docs = external_docs(SAMKinds.SECRET)
        self.assertEqual(docs["url"], "https://docs.smarter.sh/smarter-resources/smarter-secret.html")
        self.assertEqual(external_docs("Secret"), docs)
        with self.assertRaises(ValueError):
            external_docs("Spaceship")

    def test_manifest_schema(self):
        """The schema is the model's own, and the link."""
        schema = manifest_schema("Secret", Manifest)
        self.assertEqual(schema.pop("externalDocs"), external_docs("Secret"))
        self.assertEqual(schema, Manifest.model_json_schema())

    def test_deprecated(self):
        """The schema of a deprecated kind says so, and that of the kind that replaces it doesn't."""
        self.assertIs(manifest_schema("Plugin", Manifest)["deprecated"], True)
        self.assertIs(kind_annotations(SAMKinds.AUTH_TOKEN)["deprecated"], True)
        for kind in ("StaticPlugin", "AuthToken", "Secret"):
            self.assertNotIn("deprecated", kind_annotations(kind))
