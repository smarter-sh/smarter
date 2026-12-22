"""Tests of smarter.apps.backoffice.llmtool.extension.inspection."""

import sys
import time
from unittest.mock import patch

from cache_results import lazy_cache
from pydantic import JsonValue

from smarter.apps.backoffice.llmtool.extension import inspection
from smarter.apps.backoffice.llmtool.extension.archive import ExtensionArchive
from smarter.apps.backoffice.llmtool.extension.exceptions import (
    SmarterExtensionLoadError,
)
from smarter.apps.backoffice.llmtool.extension.loader import (
    load_archive,
    publish_archive_bytes,
    unload,
)
from smarter.apps.backoffice.llmtool.models import ExtensionTrustBadge, ExtensionVersion
from smarter.apps.backoffice.llmtool.runner import ToolCall

from .mixins import SANDBOXED, ExtensionTestMixin, fixture_archive

SPEC: dict[str, JsonValue] = {"name": "echo", "description": "Echo.", "parameters": {"type": "object"}, "cache_ttl": 0}


class TestInspection(ExtensionTestMixin):
    """Test finding an extension's tools, and checking what its code says of them."""

    def version(self) -> ExtensionVersion:
        """Install echo, and return its version as an older Smarter saved it, without its tools."""
        extension = self.install_echo()
        version = ExtensionVersion.objects.get(extension=extension)
        ExtensionVersion.objects.filter(pk=version.pk).update(tool_specs=None)
        self.addCleanup(lazy_cache.delete, f"{inspection.FAILURE_CACHE_KEY_PREFIX}{version.sha256}")
        return ExtensionVersion.objects.defer("archive").get(pk=version.pk)

    def test_specs_match_the_code(self):
        """The saved tools are the ones that the extension's code defines."""
        version = self.install_echo().installed_version
        assert version is not None
        loaded = load_archive(ExtensionArchive(fixture_archive("echo")))
        for spec in inspection.tool_specs_for(version):
            tool = loaded.tools[spec.name]
            self.assertEqual(spec.description, tool.tool_description())
            self.assertEqual(spec.parameters, tool.parameters())
            self.assertEqual(spec.cache_ttl, tool.cache_ttl)

    def test_saved_once(self):
        """A version without saved tools is inspected the first time, and not again."""
        version = self.version()
        self.assertEqual(len(inspection.tool_specs_for(version)), 5)
        again = ExtensionVersion.objects.get(pk=version.pk)
        with patch.object(inspection, "run_inspection") as run_inspection:
            self.assertEqual(len(inspection.tool_specs_for(again)), 5)
        run_inspection.assert_not_called()

    def test_failure_is_remembered(self):
        """After a failed inspection, the next prompts fail at once, rather than wait for the worker again."""
        version = self.version()
        with patch.object(inspection, "run_inspection", side_effect=SmarterExtensionLoadError("no worker")) as run:
            for _ in range(2):
                with self.assertRaisesRegex(SmarterExtensionLoadError, "no worker"):
                    inspection.tool_specs_for(version)
        self.assertEqual(run.call_count, 1)

    def test_sandbox_problem(self):
        """Without a sandbox, every badge but Official is refused; with one, none is."""
        self.assertEqual(inspection.OFFICIAL_TRUST_BADGE, ExtensionTrustBadge.OFFICIAL)
        for badge in ExtensionTrustBadge.values:
            with self.subTest(badge=badge):
                self.assertIsNone(inspection.sandbox_problem(badge))
                with patch(SANDBOXED, return_value=False):
                    self.assertEqual(inspection.sandbox_problem(badge) is None, badge == "official")

    def test_not_imported_without_a_sandbox(self):
        """An installed version that isn't Official isn't imported by the app to fill in its tools."""
        version = self.version()
        with patch(SANDBOXED, return_value=False), patch.object(inspection, "get_tool_runner") as get_tool_runner:
            with self.assertRaisesRegex(SmarterExtensionLoadError, "no sandbox"):
                inspection.tool_specs_for(version)
        get_tool_runner.assert_not_called()

    def test_executor_failures(self):
        """Code that doesn't import, is too slow, or describes its tools badly is a failure, not an exception."""
        archive = ExtensionArchive(fixture_archive("broken"))
        publish_archive_bytes(archive.sha256, archive.data)
        result = inspection.execute_inspection_call(
            inspection.ExtensionInspectionCall(slug="broken", sha256=archive.sha256)
        )
        self.assertIn("broken on purpose", result.failure or "")
        call = inspection.ExtensionInspectionCall(slug="echo", sha256="0" * 64, timeout=0.05)
        with patch.object(inspection, "load_by_key", side_effect=lambda *args: time.sleep(0.5)):
            self.assertIn("within 0.05 seconds", inspection.execute_inspection_call(call).failure or "")
        with patch.object(inspection, "load_by_key", side_effect=RuntimeError("boom")):
            result = inspection.execute_inspection_call(call.model_copy(update={"timeout": 5}))
        self.assertIn("RuntimeError: boom", result.failure or "")
        with self.assertRaises(TypeError):
            inspection.execute_inspection_call(ToolCall(kind="other"))

    def test_untrusted_answers(self):
        """An answer that isn't a valid list of the manifest's tools is refused."""
        manifest = ExtensionArchive(fixture_archive("spy")).manifest
        self.assertEqual(len(inspection.parse_tool_specs("spy", [SPEC], manifest)), 1)
        refused: dict[str, JsonValue] = {
            "no list": None,
            "no tools": [],
            "more tools than declared": [SPEC, {**SPEC, "name": "other"}],
            "a bad name": [{**SPEC, "name": "not a name"}],
            "no description": [{**SPEC, "description": ""}],
            "a long description": [{**SPEC, "description": "x" * 1025}],
            "an unknown field": [{**SPEC, "extra": 1}],
            "a negative cache time": [{**SPEC, "cache_ttl": -1}],
            "parameters of another type": [{**SPEC, "parameters": {"type": "string"}}],
            "too much": [{**SPEC, "parameters": {"type": "object", "x": "x" * inspection.MAX_TOOL_SPECS_LENGTH}}],
        }
        for label, value in refused.items():
            with self.subTest(label=label):
                with self.assertRaises(SmarterExtensionLoadError):
                    inspection.parse_tool_specs("spy", value, manifest)

    def test_the_app_does_not_import_the_code(self):
        """With the runner's answer given, an install and a prompt leave the extension's modules out of this process."""
        unload("spy")
        answer = [inspection.ExtensionToolSpec(name="spy", description="x", parameters={"type": "object"}, cache_ttl=0)]
        with patch("smarter.apps.backoffice.llmtool.extension.installer.inspect_extension", return_value=answer):
            extension = self.installer.install(fixture_archive("spy"))
        self.installer.enable(extension)
        self.assertEqual([spec.name for spec in inspection.tool_specs_for(extension.installed_version)], ["spy"])  # type: ignore[arg-type]
        self.installer.disable(extension)
        self.installer.uninstall(extension)
        self.assertEqual([name for name in sys.modules if name.startswith("smarter_extensions.spy")], [])
