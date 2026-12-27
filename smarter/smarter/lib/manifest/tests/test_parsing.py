"""Test :mod:`smarter.lib.manifest.parsing`."""

import os
import tempfile

from smarter.lib import json
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.manifest.parsing import (
    manifest_to_yaml,
    parse_manifest,
    read_manifest_file,
    yaml_error_summary,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

YAML_MANIFEST = """
apiVersion: smarter.sh/v1
kind: Guardrail
metadata:
  name: test-guardrail
  description: A guardrail.
  version: 1.0.0
spec:
  config:
    provider: openai
"""

EXPECTED = {
    "apiVersion": "smarter.sh/v1",
    "kind": "Guardrail",
    "metadata": {"name": "test-guardrail", "description": "A guardrail.", "version": "1.0.0"},
    "spec": {"config": {"provider": "openai"}},
}


class TestParseManifest(SmarterTestBase):
    """Test :func:`parse_manifest`."""

    def test_yaml(self):
        """YAML text is parsed into a dict."""
        self.assertEqual(parse_manifest(YAML_MANIFEST), EXPECTED)

    def test_json(self):
        """JSON text is parsed into the same dict."""
        self.assertEqual(parse_manifest(json.dumps(EXPECTED)), EXPECTED)

    def test_json_with_an_emoji(self):
        """
        An emoji outside the Basic Multilingual Plane survives JSON's escapes as one character.

        ``json.dumps`` writes 🌧 as ``"\\ud83c\\udf27"``, which PyYAML would read as two lone
        surrogates, as RepositoryLoader.apply_manifest() passes every example manifest.
        """
        prompt = "Begin with a weather emoji, such as ☀️, 🌧️ or ❄️."
        manifest = {**EXPECTED, "spec": {"config": {"provider": "openai", "prompt": prompt}}}
        text = json.dumps(manifest, ensure_ascii=True)
        self.assertIn("\\ud83c\\udf27", text)
        data = parse_manifest(text)
        self.assertEqual(data["spec"]["config"]["prompt"], prompt)

    def test_dict(self):
        """A dict is returned as is."""
        self.assertIs(parse_manifest(EXPECTED), EXPECTED)

    def test_not_text(self):
        """Anything other than text or a dict is not a manifest."""
        with self.assertRaises(SAMValidationError) as context:
            parse_manifest(42)  # type: ignore[arg-type]
        self.assertIn("not a int", str(context.exception))

    def test_invalid_yaml(self):
        """Text that is not YAML is not a manifest."""
        with self.assertRaises(SAMValidationError) as context:
            parse_manifest("kind: [unclosed")
        self.assertIn("not valid YAML or JSON", str(context.exception))

    def test_invalid_yaml_is_not_quoted(self):
        """The error says where the YAML is invalid, without the text, which may be a credential."""
        for value in ("*hunter2", "!hunter2 x", "[hunter2", "'hunter2"):
            with self.subTest(value=value):
                with self.assertRaises(SAMValidationError) as context:
                    parse_manifest(f"spec:\n  value: {value}\n")
                message = str(context.exception)
                self.assertIn("line ", message)
                self.assertNotIn("hunter2", message)

    def test_yaml_error_summary_without_a_position(self):
        """An error that isn't PyYAML's own has only a type."""
        self.assertEqual(yaml_error_summary(ValueError("hunter2")), "ValueError")

    def test_not_an_object(self):
        """YAML that is not an object, e.g. a list or a plain string, is not a manifest."""
        for text in ("- a\n- b\n", "just a string", ""):
            with self.subTest(text=text):
                with self.assertRaises(SAMValidationError) as context:
                    parse_manifest(text)
                self.assertIn("must be a YAML object", str(context.exception))


class TestReadManifestFile(SmarterTestBase):
    """Test :func:`read_manifest_file`."""

    def test_read(self):
        """A manifest file is read and parsed into a dict."""
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as file:
            file.write(YAML_MANIFEST)
        try:
            self.assertEqual(read_manifest_file(file.name), EXPECTED)
        finally:
            os.remove(file.name)

    def test_missing_file(self):
        """A file that does not exist raises FileNotFoundError."""
        with self.assertRaises(FileNotFoundError):
            read_manifest_file("/nonexistent/manifest.yaml")


class TestManifestToYaml(SmarterTestBase):
    """Test :func:`manifest_to_yaml`."""

    def test_fields_keep_their_order(self):
        """The fields are written in the dict's order, apiVersion first, as smarter describe prints them."""
        text = manifest_to_yaml(EXPECTED)
        first_keys = [line.split(":")[0] for line in text.splitlines() if not line.startswith(" ")]
        self.assertEqual(first_keys, ["apiVersion", "kind", "metadata", "spec"])

    def test_block_style(self):
        """Nested objects are written as indented blocks, not inline braces."""
        text = manifest_to_yaml(EXPECTED)
        self.assertIn("spec:\n  config:\n    provider: openai\n", text)
        self.assertNotIn("{", text)

    def test_unicode_is_written_as_is(self):
        """A character outside ASCII is written as itself, not as an escape."""
        text = manifest_to_yaml({"description": "Météo 🌧"})
        self.assertEqual(text, "description: Météo 🌧\n")

    def test_round_trip(self):
        """Parse_manifest() reads the YAML back into the same manifest."""
        self.assertEqual(parse_manifest(manifest_to_yaml(EXPECTED)), EXPECTED)
