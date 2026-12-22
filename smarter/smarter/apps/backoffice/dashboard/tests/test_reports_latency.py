"""Test :mod:`smarter.apps.backoffice.dashboard.reports.latency`: how long requests took."""

from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from typing import Optional
from unittest.mock import patch

from smarter.apps.backoffice.dashboard.reports import latency
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.core.account.api.web.reports.contract import (
    MAX_SLOWEST_REQUESTS,
    LatencyQuery,
    LatencyReport,
    LatencyTimes,
)
from smarter.apps.core.account.models import Charge, ChargeTypes, User, UserProfile
from smarter.apps.core.account.tasks.billing import create_charge
from smarter.apps.core.account.tests.account_reports_fixtures import (
    AccountReportsTestBase,
)
from smarter.apps.core.journal.context import new_journal_key
from smarter.apps.core.journal.models import SAMJournal
from smarter.apps.core.journal.tasks.entries import (
    SAMJournalEntryRecord,
    write_journal_entry,
)
from smarter.lib.reports.periods import UsageQueryError, today_utc
from smarter.lib.unittest.base_classes import SmarterTestBase

COUNTS = ("requests", "errors", "untimed")
"""The counts that a report's breakdowns add up to."""


class TestNearestRank(SmarterTestBase):
    """The rank of a percentile."""

    def test_nearest_rank(self):
        self.assertEqual(
            [latency.nearest_rank(percentile, 1) for percentile in latency.PERCENTILES.values()], [1, 1, 1]
        )
        self.assertEqual(
            [latency.nearest_rank(percentile, 3) for percentile in latency.PERCENTILES.values()], [2, 3, 3]
        )
        self.assertEqual(
            [latency.nearest_rank(percentile, 20) for percentile in latency.PERCENTILES.values()], [10, 19, 20]
        )
        self.assertEqual(
            [latency.nearest_rank(percentile, 1000) for percentile in latency.PERCENTILES.values()], [500, 950, 990]
        )


class TestLatency(AccountReportsTestBase):
    """
    The requests of the last days.

    The non-admin user's:

    - today, to an LLMClient: 20 prompts that took 100, 200, ... 2,000 ms, answered by ``model-a`` of
      :attr:`provider`; one that failed after 30,000 ms, charged for nothing; and one with no time. Two entries of the
      same prompts, the cli's and a guardrail's, aren't requests of their own;
    - yesterday, to a Proxy: 3 that took 10, 30 and 50 ms, answered by ``model-b`` of an unknown Provider;
    - 3 days ago: the secret applied, in 5 and 7 ms, and the Secrets listed, in 3 ms.

    And one prompt of the other account's user, yesterday, that took 77,000 ms.
    """

    provider: Provider
    now: datetime
    llmclient_locator = "llmclient-deleted"
    proxy_locator = "proxy-deleted"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # the start of the day, so that no entry's day depends on when the tests run.
        cls.now = datetime.combine(today_utc(), datetime.min.time(), tzinfo=dt_timezone.utc)
        cls.provider = Provider.objects.create(
            name=f"test_latency_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            base_url="https://api.example.com/v1/",
        )
        student = cls.non_admin_user
        model_a = ["model-a", cls.provider.record_locator]
        for number in range(20, 0, -1):
            cls.request(student, "LLMClient", "prompt", 0, number * 100, cls.llmclient_locator, charged=model_a)
        cls.request(student, "LLMClient", "prompt", 0, 30_000, cls.llmclient_locator, status_code=504)
        cls.request(student, "LLMClient", "prompt", 0, None, cls.llmclient_locator, charged=model_a)
        cls.request(student, "Prompt", "prompt", 0, 9_999, cls.llmclient_locator)
        cls.request(student, "Guardrail", "prompt", 0, 8_888, "guardrail-deleted")
        for duration_ms in (50, 10, 30):
            model_b = ["model-b", cls.proxy_locator]
            cls.request(student, "Proxy", "passthrough", 1, duration_ms, cls.proxy_locator, charged=model_b)
        for duration_ms in (7, 5):
            cls.request(student, "Secret", "apply", 3, duration_ms, cls.secret.record_locator)
        cls.request(student, "Secret", "get", 3, 3, "")
        cls.request(cls.other_user, "LLMClient", "prompt", 1, 77_000, cls.llmclient_locator)

    @classmethod
    def tearDownClass(cls):
        try:
            SAMJournal.objects.filter(user__in=[cls.non_admin_user, cls.other_user]).delete()
            Charge.objects.filter(resource_locator__in=[cls.provider.record_locator, cls.proxy_locator]).delete()
            Provider.objects.filter(pk=cls.provider.pk).delete()
        finally:
            super().tearDownClass()

    @classmethod
    def request(
        cls,
        user: User,
        thing: str,
        command: str,
        days_ago: int,
        duration_ms: Optional[int],
        resource_locator: str,
        *,
        status_code: int = 200,
        charged: Optional[list[str]] = None,
    ) -> None:
        """Journal a request, as the worker does, and charge it to an LLM and a resource."""
        key = new_journal_key()
        record = SAMJournalEntryRecord(
            key=key,
            created_at=cls.now - timedelta(days=days_ago),
            user_id=user.pk,
            thing=thing,
            command=command,
            status_code=status_code,
            request={},
            response={},
            resource_locator=resource_locator,
            duration_ms=duration_ms,
        )
        write_journal_entry(record)
        if charged is None:
            return
        model, locator = charged
        cls.journal_keys.append(key)
        create_charge(
            resource_locator=locator,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            prompt_tokens=1,
            completion_tokens=1,
            total_tokens=2,
            total_cost="0.01",
            model=model,
            journal_key=key,
        )

    def report(self, viewer: Optional[UserProfile] = None, **query) -> LatencyReport:
        """The report, as the non-admin user sees it, or another."""
        retval = latency.build_latency_report(viewer or self.non_admin_user_profile, LatencyQuery(**query))
        return retval

    def assert_times(self, times: LatencyTimes, counts: tuple, percentiles: tuple) -> None:
        """Assert a row's requests, errors and untimed, and its median, 95th and 99th percentiles."""
        self.assertEqual((times.requests, times.errors, times.untimed), counts)
        self.assertEqual((times.median_ms, times.p95_ms, times.p99_ms), percentiles)

    def test_the_totals(self):
        """The percentiles are of the 23 prompts that succeeded and have a time, the failed one is only counted."""
        report = self.report()
        self.assertEqual((report.scope, report.kind, report.granularity), ("own", "prompts", "day"))
        # by time: 10, 30, 50, 100, 200 ... 2,000: ranks 12, 22 and 23.
        self.assert_times(report.totals, (25, 1, 1), (900, 1900, 2000))
        self.assertEqual(report.commands, [])

    def test_the_periods(self):
        """Every day of the range has a row, the days without a request too."""
        report = self.report()
        self.assertEqual(len(report.periods), 30)
        today = report.periods[-1]
        self.assertEqual(today.start, self.now.date())
        self.assert_times(today, (22, 1, 1), (1000, 1900, 2000))
        self.assert_times(report.periods[-2], (3, 0, 0), (30, 50, 50))
        self.assert_times(report.periods[0], (0, 0, 0), (None, None, None))

    def test_the_resources_and_models(self):
        """The slowest first, by their 95th percentile. A deleted resource has its kind alone."""
        report = self.report()
        self.assertEqual([row.kind for row in report.resources], ["llmclient", "proxy"])
        self.assert_times(report.resources[0], (22, 1, 1), (1000, 1900, 2000))
        self.assertEqual((report.resources[0].resource_id, report.resources[0].name), (None, ""))
        rows = [(row.model, row.provider, row.requests) for row in report.models]
        self.assertEqual(rows, [("model-a", self.provider.name, 21), ("model-b", "", 3), ("", "", 1)])
        self.assert_times(report.models[2], (1, 1, 0), (None, None, None))

    def test_the_commands(self):
        """The commands have a report of their own."""
        report = self.report(kind="commands")
        self.assert_times(report.totals, (3, 0, 0), (5, 7, 7))
        rows = [(row.thing, row.command, row.median_ms, row.p95_ms) for row in report.commands]
        self.assertEqual(rows, [("Secret", "apply", 5, 7), ("Secret", "get", 3, 3)])
        names = [(row.kind, row.name, row.requests) for row in report.resources]
        self.assertEqual(names, [("secret", self.secret.name, 2), ("", "", 1)])
        self.assertEqual(report.resources[0].resource_id, self.secret.pk)
        self.assertEqual(report.models, [])

    def test_the_breakdowns_foot(self):
        """Each breakdown's counts add up to the totals', whatever the length of the periods."""
        for query in ({"kind": "prompts"}, {"kind": "commands"}, {"granularity": "week"}, {"granularity": "month"}):
            report = self.report(self.user_profile, **query)
            breakdowns: list = [report.periods, report.resources, report.models or report.commands]
            for rows in breakdowns:
                for name in COUNTS:
                    added = sum(getattr(row, name) for row in rows)
                    self.assertEqual(added, getattr(report.totals, name), (query, name))

    def test_the_slowest(self):
        """The slowest first, failed ones too, at most the limit, with who, what and which LLM."""
        report = self.report()
        self.assertEqual(len(report.slowest), MAX_SLOWEST_REQUESTS)
        failed, slowest = report.slowest[:2]
        self.assertEqual((failed.duration_ms, failed.status_code, failed.model), (30_000, 504, ""))
        self.assertEqual((slowest.duration_ms, slowest.status_code, slowest.model), (2_000, 200, "model-a"))
        self.assertEqual((slowest.thing, slowest.command), ("LLMClient", "prompt"))
        self.assertEqual((slowest.resource_kind, slowest.resource_name), ("llmclient", ""))
        self.assertEqual(slowest.username, self.non_admin_user.username)
        times = [request.duration_ms for request in report.slowest]
        self.assertEqual(times, sorted(times, reverse=True))

    def test_who_sees_what(self):
        """An administrator sees their account's requests, a superuser everyone's, and anyone else their own."""
        self.assertEqual(self.report(self.staff_user_profile).totals.requests, 25)
        self.assertEqual(self.report(self.staff_user_profile).scope, "account")
        other = self.report(self.other_user_profile)
        self.assertEqual((other.scope, other.totals.requests, other.totals.median_ms), ("own", 1, 77_000))
        everyone = self.report(self.user_profile)
        self.assertEqual(everyone.scope, "all")
        self.assertGreaterEqual(everyone.totals.requests, 26)

    def test_the_range(self):
        """A range has only its own days' requests, and starts no earlier than the journal."""
        yesterday = self.now.date() - timedelta(days=1)
        report = self.report(start=yesterday, end=yesterday)
        self.assert_times(report.totals, (3, 0, 0), (30, 50, 50))
        long_ago = self.now.date() - timedelta(days=4000)
        report = self.report(granularity="month", start=long_ago)
        self.assertEqual(report.start, report.earliest)
        with self.assertRaises(UsageQueryError):
            self.report(start=self.now.date(), end=yesterday)

    def test_nothing_and_the_journal_off(self):
        """A range without a request has no times, and the report says that the journal is off."""
        day = self.now.date() - timedelta(days=20)
        with patch.object(latency, "switch_is_active", return_value=False):
            report = self.report(start=day, end=day)
        self.assertFalse(report.journal_enabled)
        self.assert_times(report.totals, (0, 0, 0), (None, None, None))
        self.assertEqual((report.resources, report.models, report.slowest), ([], [], []))
