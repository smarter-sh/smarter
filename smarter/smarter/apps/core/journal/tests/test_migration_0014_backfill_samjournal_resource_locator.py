"""Test the journal's migration 0014, which fills ``SAMJournal.resource_locator`` on the entries made before it."""

from http import HTTPStatus
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import Mock

from django.apps import apps

from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.core.journal.context import new_journal_key
from smarter.apps.core.journal.models import SAMJournal
from smarter.apps.core.journal.storage import pack
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase

# the module's name starts with a digit, so it can't be imported with an import statement.
migration = import_module("smarter.apps.core.journal.migrations.0014_backfill_samjournal_resource_locator")


def model_with_names(rows: list[tuple[int, str]]) -> SimpleNamespace:
    """A stand-in for a historical model whose rows have the given ids and names."""
    objects = Mock()
    objects.values_list.return_value = rows
    model = SimpleNamespace(objects=objects)
    return model


class TestBackfillHelpers(SmarterTestBase):
    """Test the migration's helpers, which find the resource of an old entry from its request document."""

    def test_hashed_id_matches_the_models(self):
        """The migration's hashed id is the one that TimestampedModel.hashed_id computes for the same id."""
        for row_id in (1, 123, 999999, 1234567):
            with self.subTest(row_id=row_id):
                llmclient = LLMClient(id=row_id)
                self.assertEqual(migration.hashed_id(row_id), llmclient.hashed_id)
                self.assertEqual(migration.hashed_id(str(row_id)), llmclient.hashed_id)

    def test_skeleton(self):
        """A stored skeleton reads back as the document that was packed; anything else is None."""
        request: SmarterDictType = {"path": "/api/v1/llm-clients/1/prompt/", "method": "POST"}
        stored = pack(request)
        self.assertEqual(migration.skeleton(stored), request)
        self.assertEqual(migration.skeleton(memoryview(stored)), request)
        self.assertIsNone(migration.skeleton(None))
        self.assertIsNone(migration.skeleton(b""))
        self.assertIsNone(migration.skeleton(b"not zlib"))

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


class TestBackfillForward(SmarterTestBase):
    """Test that the migration fills an old LLMClient prompt entry's resource, and leaves other entries alone."""

    def entry(self, thing: str, command: str, request: dict) -> SAMJournal:
        """An entry without a resource, as before the migration, which is deleted after the test."""
        entry = SAMJournal.objects.create_entry(
            key=new_journal_key(),
            thing=thing,
            command=command,
            status_code=HTTPStatus.OK,
            request=request,
            response={},
        )
        self.addCleanup(SAMJournal.objects.filter(key=entry.key).delete)
        return entry

    def test_forward(self):
        prompt = self.entry("LLMClient", "prompt", {"path": "/api/v1/llm-clients/321/prompt/"})
        apply = self.entry("LLMClient", "apply", {"path": "/api/v1/llm-clients/321/prompt/"})
        migration.forward(apps, None)
        prompt.refresh_from_db()
        apply.refresh_from_db()
        self.assertEqual(prompt.resource_locator, f"llmclient-{LLMClient(id=321).hashed_id}")
        self.assertEqual(apply.resource_locator, "")
