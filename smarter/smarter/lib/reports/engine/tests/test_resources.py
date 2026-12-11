"""Test :mod:`smarter.lib.reports.engine.resources`: the resources that record locators name."""

from smarter.lib.reports.engine.resources import kind_of, resolve_resources

from .base_classes import ResourceReportsTestBase


class TestResources(ResourceReportsTestBase):
    """Record locators, resolved to kinds, ids and names."""

    def test_kind_of(self):
        self.assertEqual(kind_of("llmclient-rc2x"), "llmclient")
        self.assertEqual(kind_of("nothing"), "")

    def test_resolve_resources(self):
        """Every kind's resource is named, in one call."""
        locators = [
            self.llmclient.record_locator,
            self.provider.record_locator,
            self.guardrail.record_locator,
            self.plugin.record_locator,
            self.mcpclient.record_locator,
            self.extension.record_locator,
            self.custom_domain.record_locator,
        ]
        resolved = resolve_resources(locators)
        self.assertEqual(resolved[self.llmclient.record_locator].name, self.llmclient.name)
        self.assertEqual(resolved[self.llmclient.record_locator].resource_id, self.llmclient.pk)
        self.assertEqual(resolved[self.provider.record_locator].kind, "provider")
        self.assertEqual(resolved[self.guardrail.record_locator].name, self.guardrail.name)
        self.assertEqual(resolved[self.plugin.record_locator].kind, "pluginmeta")
        self.assertEqual(resolved[self.mcpclient.record_locator].name, self.mcpclient.name)
        self.assertEqual(resolved[self.extension.record_locator].name, "Test Reports")
        self.assertEqual(resolved[self.custom_domain.record_locator].name, self.custom_domain.name)

    def test_unknown_and_deleted_resources(self):
        """A locator of an unknown kind, or of a deleted resource, has no id and no name; empty ones are skipped."""
        resolved = resolve_resources(["widget-abc", "llmclient-zzzzzzzz", None, ""])
        self.assertEqual(set(resolved), {"widget-abc", "llmclient-zzzzzzzz"})
        self.assertEqual((resolved["widget-abc"].kind, resolved["widget-abc"].resource_id), ("widget", None))
        self.assertEqual(resolved["llmclient-zzzzzzzz"].name, "")
