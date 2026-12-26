"""Tests of smarter.apps.core.platform.sam.schemas: the JSON Schema of a kind's manifest."""

from pydantic import BaseModel

from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.core.platform.sam.schemas import external_docs, manifest_schema
from smarter.lib.unittest.base_classes import SmarterTestBase


class Manifest(BaseModel):
    """A stand-in for a kind's SAM model."""

    kind: str


class TestManifestSchema(SmarterTestBase):
    """Test external_docs() and manifest_schema()."""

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
