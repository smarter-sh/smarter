"""Test the resources that record locators identify, :mod:`smarter.apps.core.account.reports.engine.resources`."""

from smarter.apps.core.account.reports.engine.resources import (
    kind_of,
    locator_models,
    resolve_resources,
)

from .base_classes import ResourceReportsTestBase


class TestResources(ResourceReportsTestBase):
    """
    Test that a record locator resolves to its resource's kind, id and name.

    Several locators are resolved in one call. A deleted resource, or one of an unknown kind, has no id and no name. The
    resources are those of
    :class:`~smarter.apps.core.account.reports.engine.tests.base_classes.ResourceReportsTestBase`, one of every kind
    that the reports name.
    """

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

    def test_any_kind_of_resource(self):
        """A kind that the reports don't name otherwise, e.g. a Secret or an API key, is resolved too."""
        secret = self.secret.record_locator
        api_key = self.api_key.record_locator
        resolved = resolve_resources([secret, api_key])
        self.assertEqual((resolved[secret].kind, resolved[secret].resource_id), ("secret", self.secret.pk))
        self.assertEqual(resolved[secret].name, self.secret.name)
        self.assertEqual((resolved[api_key].kind, resolved[api_key].name), ("smarterauthtoken", self.api_key.name))
        self.assertIsNone(resolved[api_key].resource_id)

    def test_locator_models(self):
        """Every model with record locators, with the field that names it, if it has one."""
        models = locator_models()
        self.assertEqual(models["secret"][1], "name")
        self.assertEqual(models["extension"][1], "display_name")
        self.assertEqual(models["provider"][1], "name")
        self.assertEqual(models["charge"][1], "", "a charge has no name")
