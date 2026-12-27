"""Test the journal's migration 0020, which decodes each entry's skeleton and blobs into its request and response."""

import json
import zlib
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import Mock

from smarter.lib.unittest.base_classes import SmarterTestBase

# the module's name starts with a digit, so it can't be imported with an import statement.
migration = import_module("smarter.apps.core.journal.migrations.0020_samjournal_documents_as_json")


def compressed(value: object) -> bytes:
    """Return a value as migration 0009's storage wrote it: compact JSON, compressed with zlib."""
    text = json.dumps(value, separators=(",", ":"))
    return zlib.compress(text.encode("utf-8"))


def blob_model(blobs: dict[str, object]) -> SimpleNamespace:
    """Return a stand-in for the historical SAMJournalBlob model, which holds the given blobs by digest."""

    def filter_by_digest(digest: str) -> Mock:
        rows = Mock()
        value = blobs.get(digest)
        rows.values_list.return_value.first.return_value = compressed(value) if digest in blobs else None
        return rows

    objects = Mock()
    objects.filter.side_effect = filter_by_digest
    model = SimpleNamespace(objects=objects)
    return model


class TestDecoder(SmarterTestBase):
    """
    Test that the migration restores the documents that migration 0009's storage had split into blobs.

    That storage kept a skeleton of each document, with references to shared blobs, chains for lists, and escapes for
    dicts that resembled its own markers. A blob that was already pruned becomes None, without losing the rest of its
    document. The encoded values are built with :func:`compressed`, and the blobs come from :func:`blob_model`.
    """

    def test_a_document_without_blobs(self):
        decoder = migration.Decoder(blob_model({}))
        document = {"method": "GET", "status": 200, "messages": [{"role": "user", "content": "hi"}]}
        self.assertEqual(migration.document(decoder, compressed(document)), document)

    def test_an_empty_document(self):
        decoder = migration.Decoder(blob_model({}))
        self.assertIsNone(migration.document(decoder, b""))

    def test_a_reference_to_a_blob(self):
        decoder = migration.Decoder(blob_model({"a1": "x" * 2000}))
        skeleton = {"text": {migration.REF_KEY: "a1"}}
        self.assertEqual(migration.document(decoder, compressed(skeleton)), {"text": "x" * 2000})

    def test_a_list_stored_as_a_chain(self):
        """A chain's nodes point to their parents: the decoder reads them from the last node back to the first."""
        blobs = {
            "n1": {"parent": None, "value": {"role": "user", "content": "one"}},
            "n2": {"parent": "n1", "value": {"role": "assistant", "content": "two"}},
            "n3": {"parent": "n2", "value": {migration.REF_KEY: "big"}},
            "big": {"role": "user", "content": "y" * 2000},
        }
        decoder = migration.Decoder(blob_model(blobs))
        skeleton = {"messages": {migration.LIST_KEY: "n3", migration.LENGTH_KEY: 3}}
        expected = {
            "messages": [
                {"role": "user", "content": "one"},
                {"role": "assistant", "content": "two"},
                {"role": "user", "content": "y" * 2000},
            ]
        }
        self.assertEqual(migration.document(decoder, compressed(skeleton)), expected)

    def test_an_escaped_dict(self):
        """A document's own dict whose keys look like the storage's markers was stored escaped."""
        decoder = migration.Decoder(blob_model({}))
        skeleton = {"body": {migration.ESCAPE_KEY: {migration.REF_KEY: "not a reference"}}}
        expected = {"body": {migration.REF_KEY: "not a reference"}}
        self.assertEqual(migration.document(decoder, compressed(skeleton)), expected)

    def test_a_string_of_json(self):
        decoder = migration.Decoder(blob_model({}))
        skeleton = {"body": {migration.JSON_KEY: {"a": 1}}}
        self.assertEqual(migration.document(decoder, compressed(skeleton)), {"body": json.dumps({"a": 1})})

    def test_a_pruned_blob_leaves_the_rest_of_the_document(self):
        """A blob that was pruned before the migration becomes None; everything else of the entry is kept."""
        decoder = migration.Decoder(blob_model({}))
        skeleton = {
            "status": 200,
            "text": {migration.REF_KEY: "gone"},
            "list": {migration.LIST_KEY: "gone", migration.LENGTH_KEY: 2},
        }
        expected: dict[str, object] = {"status": 200, "text": None, "list": []}
        self.assertEqual(migration.document(decoder, compressed(skeleton)), expected)

    def test_each_blob_is_read_once(self):
        model = blob_model({"a1": "x" * 2000})
        decoder = migration.Decoder(model)
        skeleton = [{migration.REF_KEY: "a1"}, {migration.REF_KEY: "a1"}]
        migration.document(decoder, compressed(skeleton))
        self.assertEqual(model.objects.filter.call_count, 1)

    def test_pack_is_read_back_by_the_decoder(self):
        """The reverse migration stores whole documents, without blobs, which 0009's decoder reads as they are."""
        decoder = migration.Decoder(blob_model({}))
        document = {"messages": [{"role": "user", "content": "hi"}], "status": 200}
        self.assertEqual(migration.document(decoder, migration.pack(document)), document)
        self.assertEqual(migration.pack(None), b"")
