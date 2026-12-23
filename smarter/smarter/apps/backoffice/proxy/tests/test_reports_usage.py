"""Test a Proxy's usage reports, :mod:`smarter.apps.backoffice.proxy.reports.usage`."""

from datetime import date, datetime, time
from datetime import timezone as dt_timezone
from typing import cast

from smarter.apps.backoffice.proxy.api.web.reports.usage_contract import ProxyUsageQuery
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.backoffice.proxy.reports.usage import (
    TOKEN_FIELDS,
    TOTALS_FIELDS,
    ProxyUsageQueryError,
    build_report,
    proxy_entries,
)
from smarter.apps.backoffice.proxy.services import Usage
from smarter.apps.core.account.models import Charge, UserProfile
from smarter.apps.core.account.reports.scope import usage_scope
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.journal.context import new_journal_key
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.tasks.entries import (
    SAMJournalEntryRecord,
    write_journal_entry,
)
from smarter.lib.reports.contract import NO_API_KEY
from smarter.lib.reports.remainder import UNATTRIBUTED
from smarter.lib.reports.tests.footing import assert_foots

from .base_classes import ProxyTestBase, create_charges, create_request, delete_requests

KEY_NAME = "test_reports_key"
"""The name of the Smarter API key that sent two of the requests."""


class TestUsageReport(ProxyTestBase):
    """
    A Proxy's usage report: what each user may see, its filters, periods and breakdowns.

    The requests of December 2026 are the test Proxy's journal entries, and the charges that carry their keys: the
    staff user's two with an API key, one of which failed; the non-admin's two, one of which failed; the admin's;
    and another account's user's. One more is in November, outside the range. The Proxy also has charges of a
    request that wasn't journaled, which only a superuser's unfiltered totals count.
    """

    test_proxy: Proxy
    test_api_key: SmarterAuthToken
    other_user: object
    other_account: object
    other_user_profile: UserProfile
    unjournaled_charges: list[int]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_proxy = cls.create_proxy("test_reports_usage")
        cls.other_user, cls.other_account, cls.other_user_profile = mortal_user_factory()
        cls.test_api_key, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=cls.staff_user_profile,
            user=cls.staff_user,
            name=KEY_NAME,
            description="A Smarter API key, for unit testing.",
        )
        proxy = cls.test_proxy
        create_request(proxy, cls.staff_user_profile, datetime(2026, 12, 1, 10), 1000, "0.10", api_key=cls.test_api_key)
        create_request(proxy, cls.non_admin_user_profile, datetime(2026, 12, 1, 23, 59), 200, "0.02")
        create_request(proxy, cls.non_admin_user_profile, datetime(2026, 12, 3, 0, 0), status=429)
        create_request(proxy, cls.staff_user_profile, datetime(2026, 12, 4, 9), status=500, api_key=cls.test_api_key)
        create_request(proxy, cls.user_profile, datetime(2026, 12, 8, 12), 300, "0.03", model="gpt-5-mini")
        create_request(proxy, cls.other_user_profile, datetime(2026, 12, 2, 12), 5000, "0.50")
        create_request(proxy, cls.user_profile, datetime(2026, 11, 30, 23, 59), 7000, "0.70")
        # a cli apply of the Proxy names it too, but is not one of its requests: the reports count passthroughs only.
        write_journal_entry(
            SAMJournalEntryRecord(
                key=new_journal_key(),
                resource_locator=proxy.record_locator,
                api_key_locator="",
                created_at=datetime(2026, 12, 2, 9, tzinfo=dt_timezone.utc),
                user_id=cls.staff_user.pk,
                thing=SmarterJournalThings.PROXY.value,
                command=SmarterJournalCliCommands.APPLY.value,
                status_code=200,
                request={},
                response={},
            )
        )
        # charged while the journal was off: no journal key, so no entry and no siblings.
        unjournaled = Usage(200, 200, 400, "gpt-6-luna")
        when = datetime(2026, 12, 5, 6, tzinfo=dt_timezone.utc)
        cls.unjournaled_charges = create_charges(proxy, cls.user_profile, unjournaled, "0.04", when)

    @classmethod
    def tearDownClass(cls):
        Charge.objects.filter(id__in=cls.unjournaled_charges).delete()
        delete_requests(cls.test_proxy)
        cls.test_proxy.delete()
        SmarterAuthToken.objects.filter(pk=cls.test_api_key.pk).delete()
        factory_account_teardown(user=cls.other_user, account=cls.other_account, user_profile=cls.other_user_profile)  # type: ignore[arg-type]
        super().tearDownClass()

    def report(self, user_profile: UserProfile, **query):
        """The test Proxy's report of December 2026, by day unless the query says otherwise."""
        fields = {"start": date(2026, 12, 1), "end": date(2026, 12, 31), **query}
        return build_report(self.test_proxy, user_profile, ProxyUsageQuery(**fields))

    def test_the_requests_are_the_proxys_journal_entries(self):
        """Each request is one journal entry of the Proxy, as the forwarder journals it."""
        entries = proxy_entries(self.test_proxy, date(2026, 12, 1), date(2026, 12, 31))
        self.assertEqual(entries.count(), 6)
        entry = entries.filter(user_id=self.staff_user.pk, status_code=200).get()
        self.assertEqual(entry.api_key_locator, self.test_api_key.record_locator)
        request = cast(dict, entry.request)
        response = cast(dict, entry.response)
        self.assertEqual(request["path"], "chat/completions")
        self.assertEqual(response["usage"]["model"], "gpt-6-luna")
        charges = Charge.objects.filter(journal_key=entry.key)
        self.assertEqual(charges.count(), 5)

    def test_scopes(self):
        self.assertEqual(usage_scope(self.user_profile), "all")
        self.assertEqual(usage_scope(self.staff_user_profile), "account")
        self.assertEqual(usage_scope(self.non_admin_user_profile), "own")

    def test_a_superuser_sees_every_account(self):
        """A superuser's unfiltered totals count every charge of the Proxy, journaled or not."""
        report = self.report(self.user_profile)
        self.assertEqual(report.scope, "all")
        self.assertEqual(report.totals.requests, 6)
        self.assertEqual(report.totals.errors, 2)
        self.assertEqual(report.totals.total_tokens, 6900)
        self.assertAlmostEqual(report.totals.cost, 0.69)
        self.assertEqual(report.periods[4].total_tokens, 400)
        usernames = {user.username for user in report.users}
        self.assertIn(self.other_user_profile.user.username, usernames)  # type: ignore[attr-defined]

    def test_a_superusers_filtered_report_counts_journaled_requests(self):
        """With a filter, a superuser's totals count only the charges of journaled requests."""
        report = self.report(self.user_profile, api_key=NO_API_KEY)
        self.assertEqual(report.totals.requests, 4)
        # the unjournaled charges have no sibling, so no API key either.
        self.assertEqual(report.totals.total_tokens, 5900)
        report = self.report(self.user_profile, user=self.user_profile.pk)
        self.assertEqual(report.totals.total_tokens, 300)

    def test_unjournaled_tokens_have_no_user_or_account(self):
        """The tokens of a request that wasn't journaled are each breakdown's unattributed entry, with a null id."""
        report = self.report(self.user_profile)
        accounts = [account for account in report.accounts if account.account_id is None]
        self.assertEqual(len(accounts), 1)
        self.assertEqual((accounts[0].name, accounts[0].requests, accounts[0].total_tokens), (UNATTRIBUTED, 0, 400))
        users = [user for user in report.users if user.user_profile_id is None]
        self.assertEqual(len(users), 1)
        self.assertEqual((users[0].username, users[0].total_tokens), (UNATTRIBUTED, 400))
        models = [model for model in report.models if model.model == UNATTRIBUTED]
        self.assertEqual(models, [], "every charge names its model")

    def test_every_breakdown_foots(self):
        """Every scope and filter: each breakdown that the filters don't narrow adds up to the totals."""
        reports = [
            self.report(self.user_profile),
            self.report(self.staff_user_profile),
            self.report(self.non_admin_user_profile),
            self.report(self.user_profile, api_key=NO_API_KEY),
            self.report(self.user_profile, user=self.user_profile.pk),
            self.report(self.staff_user_profile, api_key=str(self.test_api_key.key_id)),
            self.report(self.staff_user_profile, user=self.non_admin_user_profile.pk),
        ]
        for report in reports:
            with self.subTest(scope=report.scope, user=report.user, api_key=report.api_key):
                if report.user is None:
                    assert_foots(self, report.users, report.totals, TOTALS_FIELDS, "users")
                if report.api_key is None:
                    assert_foots(self, report.api_keys, report.totals, TOTALS_FIELDS, "api_keys")
                assert_foots(self, report.accounts, report.totals, TOTALS_FIELDS, "accounts")
                assert_foots(self, report.models, report.totals, TOKEN_FIELDS, "models")

    def test_an_account_administrator_sees_their_account(self):
        report = self.report(self.staff_user_profile)
        self.assertEqual(report.scope, "account")
        self.assertEqual(report.totals.requests, 5)
        self.assertEqual(report.totals.total_tokens, 1500)
        self.assertAlmostEqual(report.totals.cost, 0.15)
        self.assertEqual(report.totals.errors, 2)
        usernames = {user.username for user in report.users}
        self.assertNotIn(self.other_user_profile.user.username, usernames)  # type: ignore[attr-defined]
        self.assertEqual(len(usernames), 3)

    def test_a_user_sees_only_their_own(self):
        report = self.report(self.non_admin_user_profile)
        self.assertEqual(report.scope, "own")
        self.assertEqual(report.totals.requests, 2)
        self.assertEqual(report.totals.total_tokens, 200)
        self.assertEqual([user.username for user in report.users], [self.non_admin_user_profile.user.username])

    def test_daily_periods(self):
        """One row per day of the range, with zeros for the days without requests, and requests to 23:59 UTC."""
        report = self.report(self.staff_user_profile)
        self.assertEqual(len(report.periods), 31)
        first = report.periods[0]
        self.assertEqual((first.start, first.end), (date(2026, 12, 1), date(2026, 12, 1)))
        self.assertEqual(first.requests, 2)
        self.assertEqual(first.total_tokens, 1200)
        self.assertEqual(first.prompt_tokens, 600)
        self.assertEqual(report.periods[1].requests, 0)
        self.assertEqual(report.periods[2].errors, 1)
        self.assertEqual(report.periods[3].errors, 1)

    def test_weekly_and_monthly_periods(self):
        weekly = self.report(self.staff_user_profile, granularity="week")
        self.assertEqual(weekly.periods[0].start, date(2026, 11, 30))
        self.assertEqual(weekly.periods[0].end, date(2026, 12, 6))
        self.assertEqual(weekly.periods[0].requests, 4)
        self.assertEqual(weekly.periods[1].requests, 1)
        monthly = self.report(self.staff_user_profile, granularity="month", start=date(2026, 11, 1))
        self.assertEqual([period.requests for period in monthly.periods], [1, 5])
        self.assertEqual([period.total_tokens for period in monthly.periods], [7000, 1500])
        self.assertEqual(monthly.periods[0].end, date(2026, 11, 30))

    def test_one_user(self):
        """A user's trend and detail; the key breakdown follows the user, the user breakdown does not."""
        report = self.report(self.staff_user_profile, user=self.non_admin_user_profile.pk)
        self.assertEqual(report.user, self.non_admin_user_profile.pk)
        self.assertEqual(report.totals.requests, 2)
        self.assertEqual(len(report.users), 3)
        self.assertEqual([api_key.key_id for api_key in report.api_keys], [None])

    def test_a_user_that_does_not_exist(self):
        report = self.report(self.staff_user_profile, user=999999999)
        self.assertEqual(report.totals.requests, 0)
        self.assertEqual(report.totals.total_tokens, 0)

    def test_one_api_key(self):
        """A key's trend and detail, its errors included; the user breakdown follows the key."""
        key_id = str(self.test_api_key.key_id)
        report = self.report(self.staff_user_profile, api_key=key_id)
        self.assertEqual(report.totals.requests, 2)
        self.assertEqual(report.totals.errors, 1)
        self.assertEqual(report.totals.total_tokens, 1000)
        self.assertEqual([user.username for user in report.users], [self.staff_user.username])
        self.assertEqual([(status.status, status.requests) for status in report.statuses], [(500, 1)])
        keys = {api_key.key_id: api_key for api_key in report.api_keys}
        self.assertEqual(keys[key_id].name, KEY_NAME)
        self.assertEqual((keys[key_id].requests, keys[key_id].errors), (2, 1))
        self.assertEqual((keys[None].requests, keys[None].errors), (3, 1))
        self.assertEqual(keys[None].name, UNATTRIBUTED)

    def test_requests_without_a_key(self):
        report = self.report(self.staff_user_profile, api_key=NO_API_KEY)
        self.assertEqual(report.totals.requests, 3)
        self.assertEqual(report.totals.total_tokens, 500)

    def test_breakdowns_are_costliest_first(self):
        report = self.report(self.staff_user_profile)
        costs = [user.cost for user in report.users]
        self.assertEqual(costs, sorted(costs, reverse=True))
        self.assertEqual(report.users[0].username, self.staff_user.username)

    def test_accounts_models_and_statuses(self):
        """The breakdowns by account and model are costliest first; statuses count the failed requests."""
        everyone = self.report(self.user_profile)
        account_numbers = [account.account_number for account in everyone.accounts]
        self.assertEqual(account_numbers[0], self.other_account.account_number)  # type: ignore[attr-defined]
        self.assertIn(self.account.account_number, account_numbers)
        mine = next(account for account in everyone.accounts if account.account_id == self.account.pk)
        self.assertEqual(mine.name, self.account.company_name)
        self.assertEqual((mine.requests, mine.errors, mine.total_tokens), (5, 2, 1500))

        report = self.report(self.staff_user_profile)
        self.assertEqual(len(report.accounts), 1)
        self.assertEqual([model.model for model in report.models], ["gpt-6-luna", "gpt-5-mini"])
        self.assertEqual(report.models[0].requests, 2)
        self.assertEqual(report.models[1].total_tokens, 300)
        self.assertEqual([(status.status, status.requests) for status in report.statuses], [(429, 1), (500, 1)])
        self.assertNotIn("paths", report.to_json())

    def test_breakdowns_follow_both_filters(self):
        report = self.report(self.staff_user_profile, user=self.user_profile.pk)
        self.assertEqual([model.model for model in report.models], ["gpt-5-mini"])
        self.assertEqual(report.statuses, [])
        self.assertEqual(report.accounts[0].requests, 1)

    def test_invalid_api_key(self):
        with self.assertRaises(ProxyUsageQueryError):
            self.report(self.staff_user_profile, api_key="not-a-key")

    def test_default_range_ends_today(self):
        report = build_report(self.test_proxy, self.staff_user_profile, ProxyUsageQuery(granularity="month"))
        today = datetime.combine(report.end, time.min)
        self.assertEqual(len(report.periods), 12)
        self.assertEqual(report.periods[-1].start, today.date().replace(day=1))
