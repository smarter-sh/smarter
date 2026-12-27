"""Test the pages of the example manifests and the JSON Schemas, :mod:`smarter.apps.core.docs.views.views`."""

from http import HTTPStatus

from django.test import Client

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.docs.urls import DocsReverseNames
from smarter.apps.core.docs.views.views import is_sam_kind
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.lib.django.shortcuts import reverse
from smarter.tests.resource_views import assert_console_page

DOCS = DocsReverseNames.namespace


def kind_url(name: str, kind: str) -> str:
    """
    Return the url of a kind's docs page, e.g. ``/docs/manifest/llmclient/``.

    :param name: The page's url name, e.g. ``DocsReverseNames.example_manifest``.
    :param kind: The kind, in any case.
    :returns: The url's path.
    """
    # smarter.lib.django.shortcuts.reverse takes kwargs only with one joined name.
    return reverse(f"{DOCS}:{name}", kwargs={"kind": kind})


class TestDocsViews(TestAccountMixin):
    """
    Test that anyone can open the pages that document the SAM kinds, and that an unknown kind has no page.

    A person who writes a manifest starts from these pages: the example manifest of a kind, and the JSON Schema that the
    manifest must satisfy. The web console renders them, so Django returns the same page for every url. It must
    therefore check the kind itself, or a misspelled kind would get an empty page instead of a 404.

    :meth:`setUp` signs in a user who is neither staff nor a superuser, and
    :func:`~smarter.tests.resource_views.assert_console_page` requests a page as that user and then as a visitor. The
    tests check the view and the status, not what the console shows.
    """

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.addCleanup(self.client.logout)
        self.client.force_login(self.non_admin_user)

    def test_landing_pages(self):
        """The indexes of the example manifests and the JSON Schemas are the console's pages, signed in or not."""
        for name in (DocsReverseNames.example_manifests, DocsReverseNames.json_schemas):
            with self.subTest(name=name):
                self.client.force_login(self.non_admin_user)
                assert_console_page(self, reverse(DOCS, name))

    def test_every_kind(self):
        """A visitor can open the example manifest and the JSON Schema of every SAM kind."""
        self.client.logout()
        for kind in SAMKinds.all():
            for name in (DocsReverseNames.example_manifest, DocsReverseNames.json_schema):
                with self.subTest(kind=kind, name=name):
                    response = self.client.get(kind_url(name, kind.lower()))
                    self.assertEqual(response.status_code, HTTPStatus.OK)

    def test_a_kind_page_is_the_console(self):
        """A kind's example manifest and JSON Schema are the console's pages, signed in or not."""
        assert_console_page(self, kind_url(DocsReverseNames.example_manifest, "llmclient"))
        self.client.force_login(self.non_admin_user)
        assert_console_page(self, kind_url(DocsReverseNames.json_schema, "llmclient"))

    def test_unknown_kind_is_not_found(self):
        """A kind that doesn't exist is a 404, not the console's page."""
        for name in (DocsReverseNames.example_manifest, DocsReverseNames.json_schema):
            with self.subTest(name=name):
                response = self.client.get(kind_url(name, "nosuchkind"))
                self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_is_sam_kind(self):
        """A kind matches in lower case or as it is written, and an empty or misspelled one doesn't."""
        self.assertTrue(is_sam_kind("llmclient"))
        self.assertTrue(is_sam_kind("LLMClient"))
        self.assertTrue(is_sam_kind("SmarterAuthToken"))
        self.assertFalse(is_sam_kind(""))
        self.assertFalse(is_sam_kind("llmclients"))
