"""Test a Proxy's history, :mod:`smarter.apps.backoffice.proxy.reports.history`."""

from datetime import datetime, timedelta
from unittest.mock import PropertyMock, patch

from smarter.apps.backoffice.proxy.api.web.reports.usage_contract import (
    ProxyHistoryQuery,
)
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.backoffice.proxy.reports.history import (
    build_history_page,
    cursor_of,
    document,
    parse_cursor,
    request_charges,
)
from smarter.apps.backoffice.proxy.reports.usage import ProxyUsageQueryError
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.journal.context import new_journal_key
from smarter.apps.core.journal.models import SAMJournal
from smarter.apps.core.journal.storage import JournalStorageError

from .base_classes import ProxyTestBase, create_request, delete_requests

START = datetime(2026, 12, 1, 12)
REQUESTS = 7
KEY_NAME = "test_history_key"


class TestProxyHistory(ProxyTestBase):
    """
    Paging a Proxy's requests, newest first, with a keyset over their journal entries.

    A request a minute, each with as many tokens as its index: the third with an API key, every other one of the
    staff user's; the last two at the same time, and the last a failure. Their keys sort as their indexes do, so that
    the order of the two at the same time is known.
    """

    test_proxy: Proxy
    test_api_key: SmarterAuthToken
    keys: list[str]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_proxy = cls.create_proxy("test_reports_history")
        cls.test_api_key, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=cls.staff_user_profile,
            user=cls.staff_user,
            name=KEY_NAME,
            description="A Smarter API key, for unit testing.",
        )
        prefix = new_journal_key()[:56]
        cls.keys = []
        for index in range(REQUESTS):
            user_profile = cls.non_admin_user_profile
            if index % 2:
                user_profile = cls.staff_user_profile
            api_key = None
            if index == 2:
                api_key = cls.test_api_key
            status = 200
            if index == REQUESTS - 1:
                status = 500
            minutes = min(index, 5)
            when = START + timedelta(minutes=minutes)
            key = create_request(
                cls.test_proxy,
                user_profile,
                when,
                total_tokens=index * 10,
                cost="0.01",
                status=status,
                api_key=api_key,
                model="gpt-5-mini",
                elapsed=0.1 + index / 1000,
                key=f"{prefix}{index:08x}",
            )
            cls.keys.append(key)

    @classmethod
    def tearDownClass(cls):
        delete_requests(cls.test_proxy)
        cls.test_proxy.delete()
        SmarterAuthToken.objects.filter(pk=cls.test_api_key.pk).delete()
        super().tearDownClass()

    def page(self, user_profile=None, **query):
        return build_history_page(self.test_proxy, user_profile or self.staff_user_profile, ProxyHistoryQuery(**query))

    def test_newest_first(self):
        page = self.page()
        self.assertEqual(page.scope, "account")
        self.assertEqual([entry.total_tokens for entry in page.entries], [60, 50, 40, 30, 20, 10, 0])
        self.assertEqual([entry.id for entry in page.entries], list(reversed(self.keys)))
        self.assertIsNone(page.next_cursor)
        newest = page.entries[0]
        self.assertEqual((newest.status, newest.model, newest.elapsed_ms), (500, "gpt-5-mini", 106))
        self.assertEqual((newest.method, newest.path), ("POST", "chat/completions"))
        self.assertEqual(page.entries[4].key_id, str(self.test_api_key.key_id))
        self.assertEqual(page.entries[4].key_name, KEY_NAME)
        self.assertIsNone(page.entries[3].key_id)

    def test_the_requests_tokens_are_on_its_entry(self):
        """An entry's tokens and cost are its request's charge to the Proxy, not the charges to the other resources."""
        entry = self.page().entries[1]
        self.assertEqual(entry.id, self.keys[5])
        self.assertEqual((entry.prompt_tokens, entry.completion_tokens, entry.total_tokens), (25, 25, 50))
        self.assertAlmostEqual(entry.cost, 0.01)
        self.assertEqual(entry.username, self.staff_user.username)
        self.assertEqual(entry.user_profile_id, self.staff_user_profile.pk)

    def test_a_request_without_charges(self):
        """A request that no model answered has no tokens."""
        oldest = self.page().entries[-1]
        self.assertEqual((oldest.total_tokens, oldest.cost), (0, 0.0))
        self.assertEqual(request_charges(self.test_proxy, [self.keys[0]]), {})

    def test_pages_through_every_request_once(self):
        """Pages of 2, across two requests at the same time, are every request once, in order."""
        seen: list[str] = []
        cursor = None
        pages = 0
        while True:
            page = self.page(limit=2, before=cursor)
            pages += 1
            for entry in page.entries:
                seen.append(entry.id)
            cursor = page.next_cursor
            if cursor is None:
                break
        self.assertEqual(seen, list(reversed(self.keys)))
        self.assertEqual(pages, 4)

    def test_the_cursor_splits_requests_at_the_same_time(self):
        """A page that ends between two requests at the same time continues with the other one."""
        first = self.page(limit=1)
        self.assertEqual([entry.id for entry in first.entries], [self.keys[6]])
        second = self.page(limit=1, before=first.next_cursor)
        self.assertEqual([entry.id for entry in second.entries], [self.keys[5]])

    def test_filters(self):
        self.assertEqual([entry.total_tokens for entry in self.page(errors_only=True).entries], [60])
        by_key = self.page(api_key=str(self.test_api_key.key_id))
        self.assertEqual([entry.total_tokens for entry in by_key.entries], [20])
        by_user = self.page(user=self.staff_user_profile.pk)
        self.assertEqual([entry.total_tokens for entry in by_user.entries], [50, 30, 10])

    def test_a_user_sees_only_their_own(self):
        page = self.page(self.non_admin_user_profile)
        self.assertEqual(page.scope, "own")
        self.assertEqual([entry.total_tokens for entry in page.entries], [60, 40, 20, 0])

    def test_a_superuser_sees_every_request(self):
        page = self.page(self.user_profile)
        self.assertEqual(page.scope, "all")
        self.assertEqual(len(page.entries), REQUESTS)

    def test_an_unreadable_document(self):
        """A document that can't be read, e.g. a blob that was pruned, is empty."""
        entry = SAMJournal.objects.get(key=self.keys[0])
        self.assertEqual(document(entry, "request")["path"], "chat/completions")
        error = JournalStorageError("pruned")
        with patch.object(SAMJournal, "response", new_callable=PropertyMock, side_effect=error):
            self.assertEqual(document(entry, "response"), {})
        with patch.object(SAMJournal, "request", new_callable=PropertyMock, return_value=["not", "an", "object"]):
            self.assertEqual(document(entry, "request"), {})

    def test_cursors(self):
        entry = SAMJournal.objects.get(key=self.keys[3])
        created_at, key = parse_cursor(cursor_of(entry))
        self.assertEqual((created_at, key), (entry.created_at, entry.key))
        for cursor in ("", "123", "abc_1", "1_", "1_a-b", "1-2"):
            with self.subTest(cursor=cursor):
                with self.assertRaises(ProxyUsageQueryError):
                    parse_cursor(cursor)
