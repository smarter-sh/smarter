"""Test the journal's models: :mod:`smarter.apps.core.journal.models`."""

from http import HTTPStatus

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.journal.models import SAMJournal
from smarter.common.utils import hash_factory


class TestSAMJournal(TestAccountMixin):
    """
    Test that a journal entry's request and response documents are stored and read back unchanged.

    The documents are read from the database rather than from the saved instance. :meth:`create` saves an entry and
    deletes it after the test, and :meth:`unique_text` returns a long string that no other test stores.
    """

    def create(self, request, response) -> SAMJournal:
        """Create an entry, and delete it after the test."""
        entry = SAMJournal.objects.create_entry(
            user=self.admin_user,
            thing="LLMClient",
            command="prompt",
            request=request,
            response=response,
            status_code=HTTPStatus.OK,
        )
        self.addCleanup(SAMJournal.objects.filter(key=entry.key).delete)
        return entry

    def unique_text(self) -> str:
        """A long string that no other test stores."""
        return hash_factory(length=64) * 40

    def test_documents_round_trip(self):
        """Test that the documents read from the database are the ones given."""
        request = {"url": "http://localhost:9357/api/v1/prompt/", "META": {"HTTP_HOST": "localhost"}}
        response = {"data": {"messages": [{"content": self.unique_text()}] * 3, "system": self.unique_text()}}
        entry = self.create(request, response)
        self.assertEqual(len(entry.key), 64)
        reread = SAMJournal.objects.get(key=entry.key)
        self.assertEqual(reread.request, request)
        self.assertEqual(reread.response, response)

    def test_entry_without_documents(self):
        """Test that an entry saved without documents stores JSON null for them."""
        entry = SAMJournal(thing="Guardrail", command="get")
        entry.save()
        self.addCleanup(SAMJournal.objects.filter(key=entry.key).delete)
        reread = SAMJournal.objects.get(key=entry.key)
        self.assertIsNone(reread.request)
        self.assertIsNone(reread.response)
