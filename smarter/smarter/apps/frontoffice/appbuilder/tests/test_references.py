"""Test how App Builder lists, searches and reads Smarter's own skills, ADRs, documentation and source code."""

from pathlib import Path
from unittest.mock import patch

import yaml

from smarter.apps.backoffice.mcpserver.services.manifests import manifest_kinds
from smarter.apps.frontoffice.appbuilder.assistant import references
from smarter.apps.frontoffice.appbuilder.assistant.toolkit import AppBuilderToolkit
from smarter.apps.frontoffice.appbuilder.assistant.tools import (
    EXAMPLE_MANIFESTS,
    READ_REFERENCE,
    SEARCH_REFERENCES,
)
from smarter.common.conf import smarter_settings
from smarter.lib.unittest.base_classes import SmarterTestBase

from .test_toolkit import context

ADR = "docs/source/adr/054-app-storage.rst"


class TestReferences(SmarterTestBase):
    """The files are those that the Dockerfile copied into the image that runs the tests."""

    def test_every_prompt_lists_each_adr_and_skill(self):
        """An ADR or a skill that is added to the repository reaches App Builder without any other change."""
        text = references.index_text()
        adrs = list((references.REFERENCE_FOLDER / references.ADR_FOLDER).glob("*.rst"))
        skills = list((references.REFERENCE_FOLDER / references.SKILLS_FOLDER).glob("*/SKILL.md"))
        self.assertGreater(len(adrs), 50)
        self.assertGreater(len(skills), 20)
        for filespec in [*adrs, *skills]:
            path = filespec.relative_to(references.REFERENCE_FOLDER).as_posix()
            self.assertIn(f"- `{path}`: ", text)
        self.assertNotIn("SKILL.md`: \n", f"{text}\n")
        self.assertIn(text, context().instructions())

    def test_the_documentation_site(self):
        """Its address is the platform's setting, and the example is a page that exists."""
        text = references.index_text()
        site = str(smarter_settings.platform_branding_docs_url).rstrip("/")
        self.assertIn(f"{site}/smarter-resources/smarter-database.html", text)
        self.assertTrue(references.filespec_of("docs/source/smarter-resources/smarter-database.rst").is_file())

    def test_every_kind_has_its_page(self):
        """A new kind needs its documentation page here, or App Builder isn't told where to read about it."""
        self.assertEqual(sorted(references.KIND_PAGES), manifest_kinds())
        text = references.index_text()
        for kind, page in references.KIND_PAGES.items():
            path = f"{references.RESOURCES_FOLDER}/{page}.rst"
            self.assertTrue(references.filespec_of(path).is_file(), path)
            self.assertIn(f"- {kind}: `{path}`", text)

    def test_a_description_that_is_not_yaml(self):
        """A colon in a description is part of it."""
        skill = "---\nname: x\ndescription: React code: load the other skill.\n---\n\n# X\n"
        self.assertEqual(references.description_of(skill), "React code: load the other skill.")
        self.assertEqual(references.description_of("# X\n"), "")

    def test_an_image_without_the_files(self):
        """The rest of the prompt is as before."""
        references.index_text.cache_clear()
        self.addCleanup(references.index_text.cache_clear)
        with patch.object(references, "REFERENCE_FOLDER", Path("/nowhere")):
            self.assertEqual(references.index_text(), "")

    def test_read(self):
        text, message = references.read(ADR)
        self.assertTrue(text.startswith("ADR-054:"))
        self.assertEqual(message, "")
        self.assertIn("Hard rules", references.read("CLAUDE.md")[0])
        self.assertIn(
            "class Database", references.read("smarter/smarter/apps/backoffice/storage/models/database.py")[0]
        )
        names, _ = references.read("docs/source/adr/")
        self.assertIn(ADR, names.splitlines())
        self.assertIn("skills/smarter-sam-resource/", references.read("skills")[0].splitlines())

    def test_a_long_file_is_read_in_parts(self):
        whole = (references.REFERENCE_FOLDER / ADR).read_text(encoding="utf-8").splitlines()
        parts = []
        start = 1
        with patch.object(references, "MAXIMUM_RESULT", 2_000):
            while start:
                text, message = references.read(ADR, start)
                parts.extend(text.splitlines())
                start = int(message.rsplit(" ", 1)[1].rstrip(".")) if message else 0
        self.assertEqual(parts, whole)

    def test_nothing_else_can_be_read(self):
        """Not the settings' overrides, credentials or anything outside of the listed folders."""
        paths = [
            "/etc/passwd",
            "../overrides",
            "../bootstrap-secrets",
            "smarter/smarter/apps/../../../data/.kube/config",
            "smarter/smarter/settings/base/core.py",
            "docs/source/../../../.aws/credentials",
            "skills/.hidden",
            "docs/source/adr/no-such-adr.rst",
        ]
        for path in paths:
            with self.subTest(path=path), self.assertRaises(references.UnknownReferenceError):
                references.read(path)

    def test_search(self):
        found = references.search("app storage database limits lifecycle", "docs/source/adr")
        self.assertEqual(found[0].path, ADR)
        self.assertLessEqual(len(found), references.MAXIMUM_MATCHES)
        everywhere = [match.path for match in references.search("FileStore")]
        self.assertTrue(any(path.startswith("docs/source/") for path in everywhere))
        self.assertTrue(any(path.startswith("smarter/smarter/") for path in everywhere))
        self.assertEqual(references.search("zzzqqqxxx", "skills"), [])

    def test_example_manifests(self):
        """Each kind has one, which is valid as App Builder would write it, and one call returns several."""
        kinds = manifest_kinds()
        content, unknown = references.example_manifests([*kinds, "Spaceship"])
        self.assertEqual(unknown, ["Spaceship"])
        documents = list(yaml.safe_load_all(content))
        self.assertEqual([document["kind"] for document in documents], kinds)
        toolkit = AppBuilderToolkit(context())
        found = toolkit.call(EXAMPLE_MANIFESTS, {"kinds": ["database", "FileStore"]})
        self.assertIn("kind: Database", found.content or "")
        self.assertIn("kind: FileStore", found.content or "")
        refused = toolkit.call(EXAMPLE_MANIFESTS, {"kinds": ["Spaceship"]})
        self.assertEqual(refused.status, "invalid")
        self.assertIn("LLMClient", refused.message)

    def test_the_tools(self):
        toolkit = AppBuilderToolkit(context())
        found = toolkit.call(SEARCH_REFERENCES, {"query": "approvals", "folder": "docs/source/adr"})
        self.assertEqual(found.status, "found")
        self.assertIn("046-tool-call-approvals.rst", str(found.matches))
        self.assertIn("ADR-054", toolkit.call(READ_REFERENCE, {"path": ADR}).content or "")
        self.assertEqual(toolkit.call(READ_REFERENCE, {"path": "../overrides"}).status, "invalid")
        self.assertEqual(toolkit.call(SEARCH_REFERENCES, {"query": "x y", "folder": "secrets"}).status, "invalid")
