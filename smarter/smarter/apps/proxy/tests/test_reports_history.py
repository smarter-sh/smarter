"""Test a Proxy's history, :mod:`smarter.apps.proxy.reports.history`."""

import uuid
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal

from smarter.apps.proxy.api.web.reports.usage_contract import ProxyHistoryQuery
from smarter.apps.proxy.models import Proxy, ProxyRequestRecord
from smarter.apps.proxy.reports.history import (
    build_history_page,
    cursor_of,
    parse_cursor,
)
from smarter.apps.proxy.reports.usage import ProxyUsageQueryError

from .base_classes import ProxyTestBase

KEY_ID = uuid.UUID("4f1c2a9e-0d8b-4a57-9b1e-2c3d4e5f6a7b")
START = datetime(2026, 12, 1, 12, tzinfo=dt_timezone.utc)
REQUESTS = 7


class TestProxyHistory(ProxyTestBase):
    """Paging a Proxy's requests, newest first, with a keyset."""

    test_proxy: Proxy

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_proxy = cls.create_proxy("test_reports_history")
        # a request a minute, the third with an API key, every other one of the staff user; two at the same time;
        # the last a failure.
        for index in range(REQUESTS):
            user_profile = cls.staff_user_profile if index % 2 else cls.non_admin_user_profile
            record = ProxyRequestRecord.objects.create(
                proxy=cls.test_proxy,
                account_id=cls.account.pk,
                user_profile=user_profile,
                username=user_profile.user.username,
                key_id=KEY_ID if index == 2 else None,
                key_name="test_history_key" if index == 2 else "",
                method="POST",
                path="chat/completions",
                status=500 if index == REQUESTS - 1 else 200,
                model="gpt-5-mini",
                total_tokens=index,
                cost=Decimal("0.01"),
                elapsed_ms=100 + index,
            )
            minutes = min(index, 5)
            when = START + timedelta(minutes=minutes)
            ProxyRequestRecord.objects.filter(pk=record.pk).update(created_at=when)

    @classmethod
    def tearDownClass(cls):
        ProxyRequestRecord.objects.filter(proxy=cls.test_proxy).delete()
        cls.test_proxy.delete()
        super().tearDownClass()

    def page(self, user_profile=None, **query):
        return build_history_page(self.test_proxy, user_profile or self.staff_user_profile, ProxyHistoryQuery(**query))

    def test_newest_first(self):
        page = self.page()
        self.assertEqual(page.scope, "account")
        self.assertEqual([entry.total_tokens for entry in page.entries], [6, 5, 4, 3, 2, 1, 0])
        self.assertIsNone(page.next_cursor)
        newest = page.entries[0]
        self.assertEqual((newest.status, newest.model, newest.elapsed_ms), (500, "gpt-5-mini", 106))
        self.assertEqual(page.entries[4].key_id, str(KEY_ID))
        self.assertEqual(page.entries[4].key_name, "test_history_key")

    def test_pages_through_every_request_once(self):
        """Pages of 2, across two requests at the same time, are every request once, in order."""
        seen: list[int] = []
        cursor = None
        pages = 0
        while True:
            page = self.page(limit=2, before=cursor)
            pages += 1
            seen.extend(entry.total_tokens for entry in page.entries)
            cursor = page.next_cursor
            if cursor is None:
                break
        self.assertEqual(seen, [6, 5, 4, 3, 2, 1, 0])
        self.assertEqual(pages, 4)

    def test_filters(self):
        self.assertEqual([entry.total_tokens for entry in self.page(errors_only=True).entries], [6])
        self.assertEqual([entry.total_tokens for entry in self.page(api_key=str(KEY_ID)).entries], [2])
        by_user = self.page(user=self.staff_user_profile.pk)
        self.assertEqual([entry.total_tokens for entry in by_user.entries], [5, 3, 1])

    def test_a_user_sees_only_their_own(self):
        page = self.page(self.non_admin_user_profile)
        self.assertEqual(page.scope, "own")
        self.assertEqual([entry.total_tokens for entry in page.entries], [6, 4, 2, 0])

    def test_cursors(self):
        record = ProxyRequestRecord.objects.filter(proxy=self.test_proxy).first()
        assert record is not None
        created_at, record_id = parse_cursor(cursor_of(record))
        self.assertEqual((created_at, record_id), (record.created_at, record.pk))
        for cursor in ("", "123", "abc_1", "1_abc", "1-2"):
            with self.subTest(cursor=cursor):
                with self.assertRaises(ProxyUsageQueryError):
                    parse_cursor(cursor)
