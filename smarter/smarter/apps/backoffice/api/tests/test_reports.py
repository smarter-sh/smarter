"""
Test the cli's usage reports: :mod:`smarter.apps.backoffice.api.reports.usage` and :mod:`smarter.apps.backoffice.api.reports.history`.

The journal entries of May 2034, as the cli leaves them:

1. day 1, the superuser, with no key: ``apply`` of an LLMClient that has since been deleted;
2. day 1, anonymous: ``example_manifest`` of a Secret;
3. day 2, the account's administrator, with the API key: ``apply`` of the test Secret;
4. day 3, the administrator, with the API key: ``delete`` of the test Secret;
5. day 3, the non-admin: ``describe`` of an LLMClient, which failed (404);
6. day 10, a user of another account: ``get`` of Secrets, which failed (500);
7. day 11, the non-admin: a ``prompt`` of the cli (thing ``Prompt``), sent to the deleted LLMClient.

They aren't the cli's, so the reports leave them out: day 11's ``prompt`` journaled by the LLMClient itself, a
Proxy's ``passthrough`` and a ``chat_config``. The non-admin's first command was a ``whoami`` on April 30, before the
range, so they are not a new user in May.
"""

from datetime import date, datetime
from datetime import timezone as dt_timezone
from http import HTTPStatus
from typing import Optional

from smarter.apps.backoffice.api.reports.history import build_history_page
from smarter.apps.backoffice.api.reports.usage import (
    ANONYMOUS_USERNAME,
    build_usage_report,
)
from smarter.apps.backoffice.api.web.cli.reports.contract import (
    CliHistoryQuery,
    CliUsageQuery,
    CliUsageReport,
)
from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.journal.context import new_journal_key
from smarter.apps.core.journal.models import SAMJournal
from smarter.apps.core.secret.models import Secret
from smarter.lib.reports.contract import NO_API_KEY
from smarter.lib.reports.periods import UsageQueryError

START = date(2034, 5, 1)
END = date(2034, 5, 31)
DELETED_LLMCLIENT = "llmclient-rMTk5OTk5OTk5x"
"""The record locator of an LLMClient that doesn't exist."""


def at(month: int, day: int) -> datetime:
    """Noon, UTC, of a day of 2034."""
    retval = datetime(2034, month, day, 12, tzinfo=dt_timezone.utc)
    return retval


class CliReportsTestBase(TestAccountMixin):
    """The commands of the module's docstring, recorded once per class."""

    staff_user: User
    staff_user_profile: UserProfile
    other_user: User
    other_account: object
    other_user_profile: UserProfile
    secret: Secret
    api_key: SmarterAuthToken
    keys: list[str]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.staff_user, _, cls.staff_user_profile = mortal_user_factory(account=cls.account)
        cls.staff_user.is_staff = True
        cls.staff_user.save()
        cls.other_user, cls.other_account, cls.other_user_profile = mortal_user_factory()
        cls.secret = Secret.objects.create(
            user_profile=cls.staff_user_profile,
            name=f"test_cli_reports_{cls.hash_suffix}",
            description="A secret, for unit testing.",
            encrypted_value=Secret.encrypt("not-a-real-secret"),
        )
        cls.api_key, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user=cls.staff_user,
            user_profile=cls.staff_user_profile,
            name=f"test_cli_reports_{cls.hash_suffix}"[:50],
            description="A Smarter API key, for unit testing.",
        )
        cls.keys = []
        secret = cls.secret.record_locator
        admin, staff, non_admin, other = cls.admin_user, cls.staff_user, cls.non_admin_user, cls.other_user
        cls.entry(at(4, 30), non_admin, "account", "whoami")
        cls.entry(at(5, 1), admin, "LLMClient", "apply", locator=DELETED_LLMCLIENT)
        cls.entry(at(5, 1), None, "Secret", "example_manifest")
        cls.entry(at(5, 2), staff, "Secret", "apply", locator=secret, api_key=True, message="Secret applied")
        cls.entry(at(5, 3), staff, "Secret", "delete", locator=secret, api_key=True)
        cls.entry(at(5, 3), non_admin, "LLMClient", "describe", status=404, error="LLMClient x not found")
        cls.entry(at(5, 10), other, "Secret", "get", status=500)
        cls.entry(at(5, 11), non_admin, "Prompt", "prompt", locator=DELETED_LLMCLIENT)
        # not the cli's
        cls.entry(at(5, 11), non_admin, "LLMClient", "prompt", locator=DELETED_LLMCLIENT)
        cls.entry(at(5, 11), non_admin, "ChatConfig", "chat_config", locator=DELETED_LLMCLIENT)
        cls.entry(at(5, 12), staff, "Proxy", "passthrough")

    @classmethod
    def tearDownClass(cls):
        try:
            SAMJournal.objects.filter(key__in=cls.keys).delete()
            SmarterAuthToken.objects.filter(pk=cls.api_key.pk).delete()
            Secret.objects.filter(pk=cls.secret.pk).delete()
            factory_account_teardown(user=cls.other_user, account=cls.other_account, user_profile=cls.other_user_profile)  # type: ignore[arg-type]
            factory_account_teardown(user=cls.staff_user, account=None, user_profile=cls.staff_user_profile)
        finally:
            super().tearDownClass()

    # pylint: disable=too-many-arguments
    @classmethod
    def entry(
        cls,
        when: datetime,
        user: Optional[User],
        thing: str,
        command: str,
        status: int = HTTPStatus.OK,
        locator: str = "",
        api_key: bool = False,
        message: Optional[str] = None,
        error: Optional[str] = None,
    ) -> None:
        """A journal entry of a command, as its response journals it, deleted after the class."""
        response: dict = {"message": message} if message else {}
        if error:
            response = {"error": {"description": error}}
        key = new_journal_key()
        SAMJournal.objects.create_entry(
            key=key,
            created_at=when,
            user_id=user.pk if user is not None else None,
            thing=thing,
            command=command,
            status_code=status,
            resource_locator=locator,
            api_key_locator=cls.api_key.record_locator if api_key else "",
            request={},
            response=response,
        )
        cls.keys.append(key)

    def usage(self, user_profile: Optional[UserProfile] = None, **query) -> CliUsageReport:
        """The report of May 2034, by month unless the query says otherwise."""
        fields = {"start": START, "end": END, "granularity": "month", **query}
        retval = build_usage_report(user_profile or self.user_profile, CliUsageQuery.model_validate(fields))
        return retval


class TestCliUsageReport(CliReportsTestBase):
    """The cli's usage report: its scopes, filters, periods and breakdowns."""

    def test_a_superusers_report(self):
        """Every cli command, and only the cli's."""
        report = self.usage()
        self.assertEqual(report.scope, "all")
        totals = report.totals
        self.assertEqual((totals.requests, totals.errors, totals.anonymous), (7, 2, 1))
        self.assertEqual((totals.users, totals.api_keys, totals.accounts), (4, 1, 2))
        self.assertEqual(len(report.periods), 1)
        period = report.periods[0]
        self.assertEqual((period.start, period.end, period.requests), (START, END, 7))
        self.assertEqual(period.new_users, 3, "the non-admin's first command was in April")
        self.assertEqual(period.accounts, 2)

    def test_daily_periods(self):
        report = self.usage(granularity="day")
        self.assertEqual(len(report.periods), 31)
        by_day = {period.start: period for period in report.periods}
        self.assertEqual(by_day[date(2034, 5, 3)].requests, 2)
        self.assertEqual(by_day[date(2034, 5, 3)].errors, 1)
        self.assertEqual(by_day[date(2034, 5, 3)].end, date(2034, 5, 3))
        self.assertEqual(
            [(count.command, count.requests) for count in by_day[date(2034, 5, 1)].commands],
            [
                ("apply", 1),
                ("example_manifest", 1),
            ],
        )
        self.assertEqual(by_day[date(2034, 5, 20)].requests, 0)

    def test_weekly_periods_end_on_sunday_or_at_the_ranges_end(self):
        report = self.usage(granularity="week")
        self.assertEqual(report.periods[0].start, date(2034, 5, 1))
        self.assertEqual(report.periods[0].end, date(2034, 5, 7))
        self.assertEqual(report.periods[-1].end, END)

    def test_commands_and_kinds(self):
        report = self.usage()
        commands = {command.command: command for command in report.commands}
        self.assertEqual((commands["apply"].requests, commands["apply"].users), (2, 2))
        self.assertEqual(commands["describe"].errors, 1)
        self.assertEqual(commands["prompt"].requests, 1, "only the cli's own entry of the prompt")
        self.assertEqual(commands["example_manifest"].users, 0)
        self.assertNotIn("passthrough", commands)
        self.assertNotIn("chat_config", commands)
        kinds = {kind.thing: kind for kind in report.kinds}
        self.assertEqual(kinds["Secret"].requests, 4)
        secret_commands = {count.command: count.requests for count in kinds["Secret"].commands}
        self.assertEqual(secret_commands, {"apply": 1, "delete": 1, "example_manifest": 1, "get": 1})
        self.assertEqual(report.kinds[0].thing, "Secret", "the most used first")

    def test_users_keys_and_accounts(self):
        report = self.usage()
        users = {user.username: user for user in report.users}
        self.assertEqual(users[self.staff_user.username].requests, 2)
        self.assertEqual(users[self.non_admin_user.username].first_used_at, at(4, 30))
        self.assertEqual(users[self.non_admin_user.username].last_used_at, at(5, 11))
        self.assertEqual(users[ANONYMOUS_USERNAME].requests, 1)
        self.assertIsNone(users[ANONYMOUS_USERNAME].user_profile_id)
        api_keys = {api_key.key_id: api_key for api_key in report.api_keys}
        self.assertEqual(api_keys[str(self.api_key.key_id)].requests, 2)
        self.assertEqual(api_keys[str(self.api_key.key_id)].name, self.api_key.name)
        self.assertEqual(api_keys[None].requests, 5)
        accounts = {account.account_id: account for account in report.accounts}
        self.assertEqual((accounts[self.account.pk].requests, accounts[self.account.pk].users), (5, 3))
        self.assertEqual(accounts[None].requests, 1)
        self.assertEqual(accounts[self.other_account.pk].name, self.other_account.company_name)  # type: ignore[attr-defined]

    def test_failures_and_resources(self):
        report = self.usage()
        self.assertEqual([(status.status, status.requests) for status in report.statuses], [(404, 1), (500, 1)])
        failures = {(failure.thing, failure.command, failure.status) for failure in report.failures}
        self.assertEqual(failures, {("LLMClient", "describe", 404), ("Secret", "get", 500)})
        resources = {resource.record_locator: resource for resource in report.resources}
        secret = resources[self.secret.record_locator]
        self.assertEqual((secret.kind, secret.id, secret.name), ("secret", self.secret.pk, self.secret.name))
        self.assertEqual((secret.requests, secret.changes, secret.last_used_at), (2, 2, at(5, 3)))
        deleted = resources[DELETED_LLMCLIENT]
        self.assertEqual((deleted.kind, deleted.id, deleted.name, deleted.requests), ("llmclient", None, "", 2))
        self.assertEqual(deleted.changes, 1)

    def test_an_account_administrator_sees_their_account(self):
        report = self.usage(self.staff_user_profile)
        self.assertEqual(report.scope, "account")
        self.assertEqual(report.totals.requests, 5)
        self.assertEqual(report.accounts, [])
        usernames = {user.username for user in report.users}
        self.assertNotIn(self.other_user.username, usernames)
        self.assertNotIn(ANONYMOUS_USERNAME, usernames)

    def test_a_user_sees_their_own(self):
        report = self.usage(self.non_admin_user_profile)
        self.assertEqual(report.scope, "own")
        self.assertEqual((report.totals.requests, report.totals.errors, report.totals.users), (2, 1, 1))
        self.assertEqual([user.username for user in report.users], [self.non_admin_user.username])

    def test_filters(self):
        self.assertEqual(self.usage(api_key=str(self.api_key.key_id)).totals.requests, 2)
        self.assertEqual(self.usage(api_key=NO_API_KEY).totals.requests, 5)
        self.assertEqual(self.usage(user=self.non_admin_user_profile.pk).totals.requests, 2)
        self.assertEqual(self.usage(command="apply").totals.requests, 2)
        self.assertEqual(self.usage(thing="Secret").totals.requests, 4)
        self.assertEqual(self.usage(thing="Secret", command="apply").totals.requests, 1)

    def test_invalid_queries(self):
        with self.assertRaises(UsageQueryError):
            self.usage(api_key="not-a-uuid")
        with self.assertRaises(UsageQueryError):
            self.usage(start=END, end=START)


class TestCliHistory(CliReportsTestBase):
    """The cli's commands, newest first, a page at a time."""

    def page(self, user_profile: Optional[UserProfile] = None, **query):
        """A page of the history of May 2034's and April's commands."""
        retval = build_history_page(user_profile or self.user_profile, CliHistoryQuery.model_validate(query))
        return retval

    def days(self, page) -> list[tuple[int, int]]:
        """The month and day of each of a page's commands, in 2034."""
        retval = []
        for entry in page.entries:
            if entry.created_at.year == 2034:
                retval.append((entry.created_at.month, entry.created_at.day))
        return retval

    def test_pages(self):
        first = self.page(thing="Secret", limit=2)
        self.assertEqual(self.days(first), [(5, 10), (5, 3)])
        self.assertIsNotNone(first.next_cursor)
        second = self.page(thing="Secret", limit=2, before=first.next_cursor)
        self.assertEqual(self.days(second), [(5, 2), (5, 1)])
        last = self.page(api_key=str(self.api_key.key_id), limit=2)
        self.assertIsNone(last.next_cursor, "the key sent two commands")

    def test_an_entry(self):
        """A command's sender, key, target and message."""
        page = self.page(resource=self.secret.record_locator)
        self.assertEqual([entry.command for entry in page.entries], ["delete", "apply"])
        entry = page.entries[1]
        self.assertEqual(
            (entry.username, entry.key_id, entry.key_name),
            (
                self.staff_user.username,
                str(self.api_key.key_id),
                self.api_key.name,
            ),
        )
        self.assertEqual((entry.target_kind, entry.target_name), ("secret", self.secret.name))
        self.assertEqual(entry.target_locator, self.secret.record_locator)
        self.assertEqual(entry.message, "Secret applied")

    def test_filters(self):
        errors = self.page(errors_only=True, user=self.non_admin_user_profile.pk)
        self.assertEqual(
            [(entry.command, entry.message) for entry in errors.entries], [("describe", "LLMClient x not found")]
        )
        changes = self.page(changes_only=True, api_key=str(self.api_key.key_id))
        self.assertEqual([entry.command for entry in changes.entries], ["delete", "apply"])
        anonymous = self.page(thing="Secret", command="example_manifest")
        anonymous_entries = [entry for entry in anonymous.entries if entry.created_at.year == 2034]
        self.assertEqual(anonymous_entries[0].username, ANONYMOUS_USERNAME)
        self.assertIsNone(anonymous_entries[0].key_id)

    def test_scope(self):
        own = self.page(self.non_admin_user_profile)
        self.assertEqual(own.scope, "own")
        self.assertEqual(self.days(own), [(5, 11), (5, 3), (4, 30)])
        account = self.page(self.staff_user_profile, thing="Secret")
        self.assertEqual(self.days(account), [(5, 3), (5, 2)])

    def test_an_invalid_cursor(self):
        with self.assertRaises(UsageQueryError):
            self.page(before="not-a-cursor")
