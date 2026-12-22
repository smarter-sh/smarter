"""Test :mod:`smarter.apps.backoffice.dashboard.reports.errors`: the requests that failed, and why."""

from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from typing import Optional
from unittest.mock import PropertyMock, patch

from pydantic import JsonValue

from smarter.apps.backoffice.dashboard.reports import errors
from smarter.apps.backoffice.dashboard.reports.errors import (
    GROUP_CONDITIONS,
    build_errors_report,
    build_failed_requests_page,
    group_of,
)
from smarter.apps.core.account.api.web.reports.contract import (
    ErrorCounts,
    ErrorsQuery,
    ErrorsReport,
    FailedRequestsPage,
    FailedRequestsQuery,
)
from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.account.tests.account_reports_fixtures import (
    AccountReportsTestBase,
)
from smarter.apps.core.journal.context import new_journal_key
from smarter.apps.core.journal.models import SAMJournal
from smarter.apps.core.journal.storage import JournalStorageError
from smarter.apps.core.journal.tasks.entries import (
    SAMJournalEntryRecord,
    write_journal_entry,
)
from smarter.lib.reports.periods import UsageQueryError, today_utc

GROUPS = ("sign_in", "limits", "rejected", "server")
"""The reasons, whose counts add up to the errors."""


def api_error(error_class: str, description: Optional[str]) -> JsonValue:
    """The response of a failed command, as the api journals it."""
    error: JsonValue = {"errorClass": error_class, "description": description, "stacktrace": "Traceback: secret.py"}
    return {"error": error, "api": "smarter.sh/v1", "metadata": {}}


class TestErrors(AccountReportsTestBase):
    """
    The requests of the last days.

    The non-admin user's:

    - today: the Secret applied twice, and refused twice (400), once as ``secret``, and once more with a 500; an
      LLMClient's prompt that succeeded, and one over its limit (429), which the cli's entry of the same prompt follows;
    - yesterday: a Proxy's request that the provider refused (401);
    - 2 days ago: a cli's prompt that failed (500) before an LLMClient answered it.

    The staff user's: today, a Guardrail that doesn't exist (404). The other account's user's: yesterday, a 403. And
    today, a cli's prompt and a command that nobody signed in for (401).
    """

    now: datetime
    keys: list[str]
    llmclient_locator = "llmclient-deleted"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # just after the day started, so that no entry's day depends on when the tests run.
        cls.now = datetime.combine(today_utc(), datetime.min.time(), tzinfo=dt_timezone.utc) + timedelta(seconds=30)
        cls.keys = []
        student = cls.non_admin_user
        locator = cls.secret.record_locator
        rejected = api_error("SAMBrokerError", "The manifest is invalid")
        cls.request(student, "Secret", "apply", 0, 200, locator=locator)
        cls.request(student, "Secret", "apply", 0, 201, locator=locator)
        cls.request(student, "Secret", "apply", 0, 400, locator=locator, response=rejected)
        cls.request(student, "secret", "apply", 0, 400, locator=locator, response=rejected)
        cls.request(student, "Secret", "apply", 0, 500, locator=locator, response=api_error("ValueError", None))
        cls.request(student, "LLMClient", "prompt", 0, 200, locator=cls.llmclient_locator)
        limit = api_error("PromptChatApiLLMProviderError", "Too many requests")
        cls.request(student, "LLMClient", "prompt", 0, 429, locator=cls.llmclient_locator, response=limit)
        cls.request(student, "Prompt", "prompt", 0, 429, response=limit, seconds=0.004)
        body: JsonValue = {"error": {"message": "Incorrect API key provided", "type": "invalid_request_error"}}
        provider: JsonValue = {"status": 401, "elapsed": 0.1, "body": body}
        cls.request(student, "Proxy", "passthrough", 1, 401, locator="proxy-deleted", response=provider)
        cls.request(student, "Prompt", "prompt", 2, 500, response=api_error("APIV1CLIChatViewError", "No LLMClient"))
        cls.request(cls.staff_user, "Guardrail", "describe", 0, 404, response=api_error("NotFound", "No such one"))
        cls.request(cls.other_user, "Account", "get", 1, 403, response=api_error("Forbidden", "Not yours"))
        signed_out = api_error("SmarterTokenAuthenticationError", "Invalid token")
        cls.request(None, "Prompt", "prompt", 0, 401, response=signed_out)
        cls.request(None, "", "whoami", 0, 401, response=signed_out)

    @classmethod
    def tearDownClass(cls):
        try:
            SAMJournal.objects.filter(key__in=cls.keys).delete()
        finally:
            super().tearDownClass()

    @classmethod
    def request(
        cls,
        user: Optional[User],
        thing: str,
        command: str,
        days_ago: int,
        status_code: int,
        *,
        locator: str = "",
        response: JsonValue = None,
        seconds: float = 0.0,
    ) -> None:
        """Journal a request, as the worker does."""
        key = new_journal_key()
        cls.keys.append(key)
        record = SAMJournalEntryRecord(
            key=key,
            created_at=cls.now - timedelta(days=days_ago) + timedelta(seconds=seconds),
            user_id=user.pk if user is not None else None,
            thing=thing,
            command=command,
            status_code=status_code,
            request={},
            response=response if response is not None else {},
            resource_locator=locator,
        )
        write_journal_entry(record)

    def report(self, viewer: Optional[UserProfile] = None, **query) -> ErrorsReport:
        """The report, as the non-admin user sees it, or another."""
        retval = build_errors_report(viewer or self.non_admin_user_profile, ErrorsQuery(**query))
        return retval

    def page(self, viewer: Optional[UserProfile] = None, **query) -> FailedRequestsPage:
        """A page of the failed requests, as the non-admin user sees it, or another."""
        retval = build_failed_requests_page(viewer or self.non_admin_user_profile, FailedRequestsQuery(**query))
        return retval

    def assert_counts(self, counts: ErrorCounts, requests: int, *groups: int) -> None:
        """Assert a row's requests, and its sign-in, limit, rejected and server errors, which add up to its errors."""
        self.assertEqual(counts.requests, requests)
        self.assertEqual(tuple(getattr(counts, group) for group in GROUPS), groups)
        self.assertEqual(counts.errors, sum(groups))

    def test_group_of(self):
        """Every status has the reason whose condition the database finds it by."""
        self.assertIsNone(group_of(200))
        self.assertIsNone(group_of(302))
        expected = {401: "sign_in", 403: "sign_in", 402: "limits", 429: "limits", 400: "rejected", 404: "rejected"}
        expected |= {499: "rejected", 500: "server", 504: "server"}
        for status_code, group in expected.items():
            self.assertEqual(group_of(status_code), group, status_code)
        mine = SAMJournal.objects.filter(key__in=self.keys)
        for group, condition in GROUP_CONDITIONS.items():
            for status_code in mine.filter(condition).values_list("status_code", flat=True):
                self.assertEqual(group_of(status_code), group)
        found = sum(mine.filter(condition).count() for condition in GROUP_CONDITIONS.values())
        self.assertEqual(found, mine.filter(status_code__gte=400).count())

    def test_the_totals(self):
        """A prompt that is journaled twice counts once, and one that no LLMClient answered counts too."""
        report = self.report()
        self.assertEqual((report.scope, report.kind, report.granularity), ("own", "all", "day"))
        self.assert_counts(report.totals, 9, 1, 1, 2, 2)

    def test_the_kinds(self):
        """The prompts and the commands add up to every request."""
        self.assert_counts(self.report(kind="prompts").totals, 4, 1, 1, 0, 1)
        self.assert_counts(self.report(kind="commands").totals, 5, 0, 0, 2, 1)

    def test_the_periods(self):
        """Every day of the range has a row, the days without a request too."""
        report = self.report()
        self.assertEqual(len(report.periods), 30)
        self.assertEqual(report.periods[-1].start, self.now.date())
        self.assert_counts(report.periods[-1], 7, 0, 1, 2, 1)
        self.assert_counts(report.periods[-2], 1, 1, 0, 0, 0)
        self.assert_counts(report.periods[-3], 1, 0, 0, 0, 1)
        self.assert_counts(report.periods[0], 0, 0, 0, 0, 0)

    def test_the_commands(self):
        """The most errors first, with the HTTP statuses.

        Two spellings of a kind are one.
        """
        report = self.report()
        rows = [(row.thing, row.command, row.errors, row.requests) for row in report.commands]
        expected = [
            ("Secret", "apply", 3, 5),
            ("LLMClient", "prompt", 1, 2),
            ("Prompt", "prompt", 1, 1),
            ("Proxy", "passthrough", 1, 1),
        ]
        self.assertEqual(rows, expected)
        statuses = [(status.status_code, status.errors) for status in report.commands[0].statuses]
        self.assertEqual(statuses, [(400, 2), (500, 1)])

    def test_the_breakdowns_foot(self):
        """Each breakdown's errors add up to the totals', whatever the length of the periods."""
        for query in ({}, {"kind": "prompts"}, {"kind": "commands"}, {"granularity": "week"}, {"granularity": "month"}):
            report = self.report(self.user_profile, **query)
            self.assertEqual(sum(row.requests for row in report.periods), report.totals.requests)
            breakdowns: list = [report.periods, report.commands, report.users, report.accounts]
            for rows in breakdowns:
                for name in ("errors", *GROUPS):
                    added = sum(getattr(row, name) for row in rows)
                    self.assertEqual(added, getattr(report.totals, name), (query, name))

    def test_who_sees_what(self):
        """An administrator sees their account's, anyone else their own, and neither those of nobody."""
        student = self.non_admin_user.username
        report = self.report()
        self.assertEqual([(row.username, row.errors) for row in report.users], [(student, 6)])
        self.assertEqual(report.users[0].user_profile_id, self.non_admin_user_profile.pk)
        self.assertEqual(report.accounts, [])
        report = self.report(self.staff_user_profile)
        self.assertEqual(report.scope, "account")
        self.assertEqual(
            [(row.username, row.errors) for row in report.users], [(student, 6), (self.staff_user.username, 1)]
        )
        self.assertEqual(report.accounts, [])
        self.assert_counts(self.report(self.other_user_profile).totals, 1, 1, 0, 0, 0)
        usernames = {request.username for request in self.page(self.staff_user_profile).requests}
        self.assertEqual(usernames, {student, self.staff_user.username})

    def test_a_superuser(self):
        """A superuser sees every account, and the requests of nobody."""
        report = self.report(self.user_profile)
        self.assertEqual(report.scope, "all")
        accounts = {row.account_id: row for row in report.accounts}
        mine = accounts[self.account.pk]
        self.assertEqual((mine.errors, mine.users), (7, 2))
        self.assertEqual(mine.company_name, self.account.company_name)
        self.assertEqual(accounts[self.other_account.pk].errors, 1)
        self.assertGreaterEqual(accounts[None].sign_in, 2)
        self.assertEqual((accounts[None].users, accounts[None].company_name), (0, ""))
        nobody = [row for row in report.users if row.user_profile_id is None]
        self.assertEqual([row.username for row in nobody], [""])
        self.assertEqual(nobody[0].errors, accounts[None].errors)

    def test_the_failed_requests(self):
        """The newest first, with what the caller was told, and never a stack trace."""
        page = self.page()
        self.assertEqual((page.scope, page.next_cursor, len(page.requests)), ("own", None, 6))
        times = [request.created_at for request in page.requests]
        self.assertEqual(times, sorted(times, reverse=True))
        self.assertNotIn("Traceback", page.model_dump_json())
        from_cli, from_proxy = page.requests[-1], page.requests[-2]
        self.assertEqual(
            (from_cli.status_code, from_cli.error_class, from_cli.message),
            (500, "APIV1CLIChatViewError", "No LLMClient"),
        )
        self.assertEqual((from_proxy.resource_kind, from_proxy.resource_name), ("proxy", ""))
        self.assertEqual(from_proxy.error_class, "invalid_request_error")
        self.assertEqual(from_proxy.message, "Incorrect API key provided")
        crash = self.page(group="server").requests[0]
        self.assertEqual((crash.thing, crash.command, crash.status_code), ("Secret", "apply", 500))
        self.assertEqual((crash.error_class, crash.message), ("ValueError", ""))
        self.assertEqual((crash.resource_kind, crash.resource_name), ("secret", self.secret.name))
        self.assertEqual(crash.user_profile_id, self.non_admin_user_profile.pk)

    def test_the_failed_requests_agree_with_the_counts(self):
        """The list has as many requests as the report counts, for every reason and kind, and every viewer."""
        for viewer in (self.non_admin_user_profile, self.staff_user_profile, self.other_user_profile):
            for kind in ("all", "prompts", "commands"):
                totals = self.report(viewer, kind=kind).totals
                self.assertEqual(len(self.page(viewer, kind=kind).requests), totals.errors, (viewer.pk, kind))
                for group in GROUPS:
                    found = self.page(viewer, kind=kind, group=group).requests
                    self.assertEqual(len(found), getattr(totals, group), (viewer.pk, kind, group))

    def test_the_pages(self):
        """Every request is on one page, whatever the pages' size."""
        keys = [request.key for request in self.page().requests]
        found: list[str] = []
        cursor: Optional[str] = None
        for _ in range(3):
            page = self.page(limit=2, before=cursor)
            found += [request.key for request in page.requests]
            cursor = page.next_cursor
        self.assertIsNone(cursor)
        self.assertEqual(found, keys)
        with self.assertRaises(UsageQueryError):
            self.page(before="nonsense")

    def test_the_range(self):
        """A range has only its own days' requests, and starts no earlier than the journal."""
        yesterday = self.now.date() - timedelta(days=1)
        self.assert_counts(self.report(start=yesterday, end=yesterday).totals, 1, 1, 0, 0, 0)
        self.assertEqual(len(self.page(start=yesterday, end=yesterday).requests), 1)
        long_ago = self.now.date() - timedelta(days=4000)
        report = self.report(granularity="month", start=long_ago)
        self.assertEqual(report.start, report.earliest)
        with self.assertRaises(UsageQueryError):
            self.report(start=self.now.date(), end=yesterday)

    def test_nothing_and_the_journal_off(self):
        """A range without a request has no rows, and the report says that the journal is off."""
        day = self.now.date() - timedelta(days=20)
        with patch.object(errors, "switch_is_active", return_value=False):
            report = self.report(start=day, end=day)
        self.assertFalse(report.journal_enabled)
        self.assert_counts(report.totals, 0, 0, 0, 0, 0)
        self.assertEqual((report.commands, report.users), ([], []))

    def test_a_response_that_cant_be_read(self):
        """A request whose response was pruned is listed without its error."""
        with patch.object(SAMJournal, "response", new_callable=PropertyMock, side_effect=JournalStorageError("gone")):
            requests = self.page().requests
        self.assertEqual(len(requests), 6)
        self.assertEqual({(request.error_class, request.message) for request in requests}, {("", "")})
