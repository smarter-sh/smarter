"""Test the journal's migration 0014, which fills ``SAMJournal.resource_locator`` on the entries made before it."""

from importlib import import_module
from types import SimpleNamespace
from unittest.mock import Mock

from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.unittest.base_classes import SmarterTestBase

# the module's name starts with a digit, so it can't be imported with an import statement.
migration = import_module("smarter.apps.core.journal.migrations.0014_backfill_samjournal_resource_locator")


def model_with_names(rows: list[tuple[int, str]]) -> SimpleNamespace:
    """Return a stand-in for a historical model whose rows have the given ids and names."""
    objects = Mock()
    objects.values_list.return_value = rows
    model = SimpleNamespace(objects=objects)
    return model


class TestBackfillHelpers(SmarterTestBase):
    """
    Test how the migration identifies the resource of an old entry from its stored request.

    The url of a prompt names an LLMClient by id, hashed id or name, and a name that several rows share identifies none
    of them. The helpers are called directly, with request documents and the stand-in models of
    :func:`model_with_names`.
    """

    def test_hashed_id_matches_the_models(self):
        """The migration's hashed id is the one that TimestampedModel.hashed_id computes for the same id."""
        for row_id in (1, 123, 999999, 1234567):
            with self.subTest(row_id=row_id):
                llmclient = LLMClient(id=row_id)
                self.assertEqual(migration.hashed_id(row_id), llmclient.hashed_id)
                self.assertEqual(migration.hashed_id(str(row_id)), llmclient.hashed_id)

    def test_unique_ids_by_name(self):
        """Only the names that one row has are kept: an ambiguous name names no row."""
        model = model_with_names([(1, "unique"), (2, "shared"), (3, "shared")])
        self.assertEqual(migration.unique_ids_by_name(model), {"unique": 1})

    def test_llmclient_locator_by_id(self):
        """A prompt sent to /api/v1/llm-clients/<id>/prompt/ names its LLMClient by id."""
        request = {"path": "/api/v1/llm-clients/123/prompt/"}
        expected = f"llmclient-{LLMClient(id=123).hashed_id}"
        self.assertEqual(migration.llmclient_locator(request, {}), expected)

    def test_llmclient_locator_by_hashed_id(self):
        """A prompt sent to /api/v1/llm-clients/<hashed id>/prompt/ names its LLMClient by that hashed id."""
        hashed_id = LLMClient(id=456).hashed_id
        request = {"path": f"/api/v1/llm-clients/{hashed_id}/prompt"}
        self.assertEqual(migration.llmclient_locator(request, {}), f"llmclient-{hashed_id}")

    def test_llmclient_locator_by_name(self):
        """A prompt sent to /api/v1/cli/prompt/<name>/ names its LLMClient when only one has that name."""
        ids_by_name = migration.unique_ids_by_name(model_with_names([(7, "stackademy"), (8, "a"), (9, "a")]))
        request = {"path": "/api/v1/cli/prompt/stackademy/"}
        expected = f"llmclient-{LLMClient(id=7).hashed_id}"
        self.assertEqual(migration.llmclient_locator(request, ids_by_name), expected)
        ambiguous = {"path": "/api/v1/cli/prompt/a/"}
        self.assertEqual(migration.llmclient_locator(ambiguous, ids_by_name), "")
        unknown = {"path": "/api/v1/cli/prompt/unknown/"}
        self.assertEqual(migration.llmclient_locator(unknown, ids_by_name), "")

    def test_llmclient_locator_without_a_prompt_path(self):
        """A request without a path, or with another path, names no LLMClient."""
        for request in ({}, {"path": None}, {"path": 42}, {"path": "/api/v1/cli/apply/"}):
            with self.subTest(request=request):
                self.assertEqual(migration.llmclient_locator(request, {}), "")

    def test_proxy_locator(self):
        """A Proxy's request names its Proxy when only one has that name."""
        ids_by_name = migration.unique_ids_by_name(model_with_names([(5, "openai"), (6, "twin"), (10, "twin")]))
        expected = f"proxy-{Proxy(id=5).hashed_id}"
        self.assertEqual(migration.proxy_locator({"proxy": "openai"}, ids_by_name), expected)
        self.assertEqual(migration.proxy_locator({"proxy": "twin"}, ids_by_name), "")
        self.assertEqual(migration.proxy_locator({"proxy": "unknown"}, ids_by_name), "")
        self.assertEqual(migration.proxy_locator({"proxy": 5}, ids_by_name), "")
        self.assertEqual(migration.proxy_locator({}, ids_by_name), "")
