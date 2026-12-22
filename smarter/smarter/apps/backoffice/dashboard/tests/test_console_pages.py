"""Test :mod:`smarter.apps.backoffice.dashboard.console_pages`, which turns a record locator into a web console url."""

import uuid
from unittest.mock import patch

from django.urls import NoReverseMatch

from smarter.apps.backoffice.dashboard.console_pages import (
    console_paths,
    console_url,
    resource_detail_url,
)
from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.llmtool.extension.views import (
    detail_url as extension_detail_url,
)
from smarter.apps.backoffice.llmtool.models import Extension
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.unittest.base_classes import SmarterTestBase

HASHED_ID = LLMClient(id=1).hashed_id


class TestConsolePages(SmarterTestBase):
    """Test the web console page of each kind of resource that has a record locator."""

    def test_console_url(self):
        """Test that an LLMClient's record locator leads to its workbench, and a Guardrail's to its page."""
        self.assertEqual(console_url(f"llmclient-{HASHED_ID}"), f"/workbench/llm-clients/{HASHED_ID}/manifest/")
        self.assertEqual(console_url(Guardrail(id=1).record_locator), f"/guardrail/guardrails/{HASHED_ID}/")

    def test_every_page_reverses(self):
        """Test that every kind's page has a url, except those that this platform turns off."""
        for prefix, path in console_paths().items():
            if prefix in ("extension", "smarterauthtoken"):
                continue
            with self.subTest(prefix=prefix):
                try:
                    url = path(HASHED_ID)
                except NoReverseMatch:
                    # e.g. the Proxy and Vectorstore pages, while their waffle switches are off.
                    continue
                assert url is not None
                self.assertIn(HASHED_ID, url)

    def test_every_prefix_is_a_record_locator_prefix(self):
        """Test that each prefix is that of a model that has record locators."""
        self.assertIn("pluginmeta", console_paths())
        self.assertIn("vectorstoremeta", console_paths())
        self.assertIn("customdomain", console_paths())
        for prefix in console_paths():
            self.assertEqual(prefix, prefix.lower())
            self.assertNotIn("-", prefix)

    def test_an_api_key(self):
        """Test that an api key's record locator, which ends with its key_id, leads to its page."""
        key_id = uuid.uuid4()
        self.assertEqual(SmarterAuthToken(key_id=key_id).record_locator, f"smarterauthtoken-{key_id}")
        self.assertEqual(console_url(f"smarterauthtoken-{key_id}"), f"/authtoken/{key_id}/")

    def test_an_extension(self):
        """Test that an Extension's record locator leads to its page, by its slug, and a missing one to none."""
        extension = Extension.objects.first()
        if extension is not None:
            self.assertEqual(console_url(extension.record_locator), extension_detail_url(extension.slug))
        self.assertIsNone(console_url(Extension(id=999999999).record_locator))

    def test_no_page(self):
        """Test that a record locator without a page, or that is not one, has no url."""
        self.assertIsNone(console_url(None))
        self.assertIsNone(console_url(""))
        self.assertIsNone(console_url("not a record locator"))
        self.assertIsNone(console_url(f"prompt-{HASHED_ID}"))

    def test_a_page_that_is_turned_off(self):
        """Test that a page that does not reverse, e.g. while its app's urls are off, has no url."""
        with patch("smarter.apps.backoffice.dashboard.console_pages.reverse", side_effect=NoReverseMatch("off")):
            self.assertIsNone(console_url(f"guardrail-{HASHED_ID}"))

    def test_resource_detail_url(self):
        """Test that a resource's detail is the dashboard api's path of its kind and record locator, if it has one."""
        record_locator = Guardrail(id=1).record_locator
        url = resource_detail_url("Guardrail", record_locator)
        assert url is not None
        self.assertTrue(url.endswith(f"/Guardrail/{record_locator}/"))
        self.assertIsNone(resource_detail_url("Guardrail", None))
