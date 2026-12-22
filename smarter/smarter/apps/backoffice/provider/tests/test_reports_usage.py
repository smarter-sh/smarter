"""Test a Provider's usage reports, :mod:`smarter.apps.backoffice.provider.reports.usage`."""

import copy
from datetime import date, datetime
from datetime import timezone as dt_timezone
from decimal import Decimal
from unittest.mock import patch

from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.guardrail.tests.base_classes import GUARDRAIL_DEFAULTS
from smarter.apps.backoffice.provider.api.web.reports.usage_contract import (
    NO_API_KEY,
    ProviderBilling,
    ProviderUsageQuery,
    ProviderUsageReport,
)
from smarter.apps.backoffice.provider.reports.usage import (
    TOTALS_FIELDS,
    UNATTRIBUTED_USERNAME,
    build_report,
    periods_of_days,
    recorded_cost,
    source_names,
    source_of,
)
from smarter.apps.backoffice.provider.tests.usage_fixtures import (
    LUNA,
    LUNA_MINI,
    UNPRICED,
    ProviderUsageTestBase,
)
from smarter.apps.core.account.models import Charge, ChargeTypes, UserProfile
from smarter.apps.core.account.reports.charges import DayTotals
from smarter.lib.reports.periods import UsageQueryError
from smarter.lib.reports.remainder import UNATTRIBUTED
from smarter.lib.reports.tests.footing import assert_foots

NOVEMBER_START = date(2026, 11, 1)
NOVEMBER_END = date(2026, 11, 30)


class TestProviderUsageReport(ProviderUsageTestBase):
    """A Provider's usage report: what each user may see, its filters, periods, breakdowns and billing."""

    def report(self, user_profile: UserProfile, **query) -> ProviderUsageReport:
        """The test Provider's report of November 2026, by day unless the query says otherwise."""
        fields = {"start": NOVEMBER_START, "end": NOVEMBER_END, **query}
        retval = build_report(self.provider, user_profile, ProviderUsageQuery(**fields))
        return retval

    def test_a_superuser_sees_every_call(self):
        """An unfiltered superuser's totals count every charge, the aggregated unjournaled calls too."""
        report = self.report(self.user_profile)
        self.assertEqual(report.scope, "all")
        self.assertEqual(report.provider_id, self.provider.pk)
        self.assertEqual(report.provider_name, self.provider.name)
        self.assertEqual((report.start, report.end), (NOVEMBER_START, NOVEMBER_END))
        self.assertEqual(report.totals.requests, 7)
        self.assertEqual(report.totals.prompt_tokens, 1440)
        self.assertEqual(report.totals.completion_tokens, 960)
        self.assertEqual(report.totals.total_tokens, 2400)
        self.assertAlmostEqual(report.totals.cost, 1.40)
        self.assertEqual(report.totals.unpriced_requests, 1)

    def test_whole_daily_periods(self):
        """A superuser's days, from the daily totals: the aggregated calls are on their day."""
        report = self.report(self.user_profile)
        self.assertEqual(len(report.periods), 30)
        by_day = {period.start: period for period in report.periods}
        self.assertEqual(by_day[date(2026, 11, 1)].requests, 0)
        self.assertEqual(by_day[date(2026, 11, 2)].requests, 1)
        self.assertEqual(by_day[date(2026, 11, 3)].requests, 2)
        self.assertEqual(by_day[date(2026, 11, 5)].requests, 3)
        self.assertEqual(by_day[date(2026, 11, 5)].total_tokens, 900)
        self.assertEqual(by_day[date(2026, 11, 9)].unpriced_requests, 1)
        self.assertEqual(by_day[date(2026, 11, 9)].end, date(2026, 11, 9))

    def test_whole_weekly_and_monthly_periods(self):
        """Weeks start on Monday; a call before the range's first day is not counted, even in its first week."""
        weekly = self.report(self.user_profile, granularity="week")
        starts = [period.start for period in weekly.periods]
        self.assertEqual(starts[0], date(2026, 10, 26))
        self.assertEqual(len(starts), 6)
        self.assertEqual([period.requests for period in weekly.periods[:3]], [0, 6, 1])
        monthly = self.report(self.user_profile, granularity="month", start=date(2026, 10, 1))
        self.assertEqual([period.requests for period in monthly.periods], [1, 7])
        self.assertAlmostEqual(monthly.periods[0].cost, 0.50)
        self.assertEqual(monthly.periods[0].end, date(2026, 10, 31))

    def test_breakdowns(self):
        """Who called the Provider, with which key, from which account, with which model, the costliest first."""
        report = self.report(self.user_profile)
        users = [(user.user_profile_id, user.requests) for user in report.users]
        expected_users = [
            (None, 3),
            (self.non_admin_user_profile.pk, 1),
            (self.staff_user_profile.pk, 1),
            (self.other_user_profile.pk, 2),
        ]
        self.assertEqual(users, expected_users)
        self.assertEqual(report.users[0].username, UNATTRIBUTED_USERNAME)
        self.assertEqual(report.users[1].username, self.non_admin_user.username)
        api_keys = [(api_key.key_id, api_key.name, api_key.requests) for api_key in report.api_keys]
        self.assertEqual(api_keys, [(None, UNATTRIBUTED, 6), (str(self.api_key.key_id), self.api_key.name, 1)])
        accounts = [(account.account_id, account.name, account.requests) for account in report.accounts]
        expected_accounts = [
            (None, UNATTRIBUTED, 3),
            (self.account.pk, self.account.company_name, 2),
            (self.other_account.pk, self.other_account.company_name, 2),
        ]
        self.assertEqual(accounts, expected_accounts)
        self.assertEqual(report.accounts[0].account_number, "")
        self.assertEqual(report.accounts[1].account_number, self.account.account_number)
        models = [(model.model, model.requests) for model in report.models]
        self.assertEqual(models, [(UNATTRIBUTED, 3), (LUNA, 2), (LUNA_MINI, 1), (UNPRICED, 1)])
        self.assertEqual(report.models[3].unpriced_requests, 1)
        self.assertEqual(report.models[3].total_tokens, 1000)

    def test_users_add_up_to_the_totals(self):
        """A whole report's aggregated calls, which no user can be named for, are one row, so the users add up."""
        report = self.report(self.user_profile)
        unattributed = report.users[0]
        self.assertIsNone(unattributed.user_profile_id)
        self.assertEqual(unattributed.total_tokens, 900)
        self.assertAlmostEqual(unattributed.cost, 0.90)
        self.assertEqual(sum(user.requests for user in report.users), report.totals.requests)
        self.assertEqual(sum(user.total_tokens for user in report.users), report.totals.total_tokens)
        self.assertAlmostEqual(sum(user.cost for user in report.users), report.totals.cost)
        self.assertEqual(sum(user.unpriced_requests for user in report.users), report.totals.unpriced_requests)

    def test_every_breakdown_foots(self):
        """Every scope and filter: each breakdown that the filters don't narrow adds up to the totals."""
        reports = [
            self.report(self.user_profile),
            self.report(self.user_profile, granularity="week"),
            self.report(self.staff_user_profile),
            self.report(self.non_admin_user_profile),
            self.report(self.user_profile, user=self.non_admin_user_profile.pk),
            self.report(self.user_profile, api_key=str(self.api_key.key_id)),
            self.report(self.user_profile, api_key=NO_API_KEY),
        ]
        for report in reports:
            with self.subTest(scope=report.scope, user=report.user, api_key=report.api_key):
                if report.user is None:
                    assert_foots(self, report.users, report.totals, TOTALS_FIELDS, "users")
                if report.api_key is None:
                    assert_foots(self, report.api_keys, report.totals, TOTALS_FIELDS, "api_keys")
                assert_foots(self, report.accounts, report.totals, TOTALS_FIELDS, "accounts")
                assert_foots(self, report.models, report.totals, TOTALS_FIELDS, "models")
                assert_foots(self, report.sources, report.totals, TOTALS_FIELDS, "sources")

    def test_no_unattributed_row_when_every_call_is_attributed(self):
        """An account administrator's totals are their charges' own, so there is no remainder row."""
        report = self.report(self.staff_user_profile)
        self.assertNotIn(None, [user.user_profile_id for user in report.users])

    def test_sources(self):
        """Each LLMClient, Proxy and Guardrail; a guardrail's call is the Guardrail's, not its LLMClient's."""
        report = self.report(self.user_profile)
        sources = [(source.source, source.name, source.requests) for source in report.sources]
        expected = [
            (None, UNATTRIBUTED, 3),
            ("proxy", self.proxy.name, 1),
            ("llmclient", self.llmclient.name, 2),
            ("guardrail", self.guardrail.name, 1),
        ]
        self.assertEqual(sources, expected)
        guardrail = report.sources[3]
        self.assertEqual(guardrail.total_tokens, 50)
        self.assertAlmostEqual(guardrail.cost, 0.05)

    def test_an_account_administrator_sees_their_account(self):
        """The staff user sees their account's calls, and no other account's users; no billing."""
        report = self.report(self.staff_user_profile)
        self.assertEqual(report.scope, "account")
        self.assertEqual(report.totals.requests, 2)
        self.assertEqual(report.totals.total_tokens, 450)
        self.assertAlmostEqual(report.totals.cost, 0.45)
        self.assertEqual(len(report.periods), 30)
        user_ids = {user.user_profile_id for user in report.users}
        self.assertEqual(user_ids, {self.staff_user_profile.pk, self.non_admin_user_profile.pk})
        self.assertEqual([account.account_id for account in report.accounts], [self.account.pk])
        self.assertEqual({source.source for source in report.sources}, {"llmclient", "proxy"})
        self.assertIsNone(report.billing)

    def test_a_user_sees_only_their_own(self):
        report = self.report(self.non_admin_user_profile)
        self.assertEqual(report.scope, "own")
        self.assertEqual(report.totals.requests, 1)
        self.assertEqual([user.user_profile_id for user in report.users], [self.non_admin_user_profile.pk])
        self.assertEqual([source.source for source in report.sources], ["proxy"])
        self.assertIsNone(report.billing)

    def test_another_accounts_user(self):
        """The other account's user sees their prompt and the guardrail's call that screened it."""
        report = self.report(self.other_user_profile)
        self.assertEqual(report.scope, "own")
        self.assertEqual(report.totals.requests, 2)
        self.assertEqual(report.totals.unpriced_requests, 1)
        self.assertEqual({source.source for source in report.sources}, {"llmclient", "guardrail"})

    def test_account_periods(self):
        """The periods of a report that is not a superuser's are from its charges."""
        weekly = self.report(self.staff_user_profile, granularity="week")
        self.assertEqual([period.requests for period in weekly.periods[:3]], [0, 2, 0])
        monthly = self.report(self.staff_user_profile, granularity="month", start=date(2026, 10, 1))
        self.assertEqual([period.requests for period in monthly.periods], [1, 2])

    def test_one_user(self):
        """The user filter; the key breakdown follows it, the user breakdown does not."""
        report = self.report(self.user_profile, user=self.staff_user_profile.pk)
        self.assertEqual(report.user, self.staff_user_profile.pk)
        self.assertEqual(report.totals.requests, 1)
        self.assertAlmostEqual(report.totals.cost, 0.15)
        self.assertEqual(sum(period.requests for period in report.periods), 1)
        self.assertEqual(len(report.users), 3)
        self.assertEqual([api_key.key_id for api_key in report.api_keys], [str(self.api_key.key_id)])
        self.assertEqual([account.account_id for account in report.accounts], [self.account.pk])

    def test_an_unknown_user(self):
        """A user that doesn't exist has no calls."""
        report = self.report(self.user_profile, user=999999999)
        self.assertEqual(report.totals.requests, 0)
        self.assertEqual(report.api_keys, [])
        self.assertEqual(len(report.users), 3)

    def test_one_api_key(self):
        """The apiKey filter; the user breakdown follows it, the key breakdown does not."""
        report = self.report(self.user_profile, api_key=str(self.api_key.key_id))
        self.assertEqual(report.api_key, str(self.api_key.key_id))
        self.assertEqual(report.totals.requests, 1)
        self.assertEqual([user.user_profile_id for user in report.users], [self.staff_user_profile.pk])
        self.assertEqual(len(report.api_keys), 2)

    def test_no_api_key(self):
        """The calls that no Smarter API key sent."""
        report = self.report(self.user_profile, api_key=NO_API_KEY)
        self.assertEqual(report.totals.requests, 3)
        self.assertAlmostEqual(report.totals.cost, 0.35)
        user_ids = {user.user_profile_id for user in report.users}
        self.assertNotIn(self.staff_user_profile.pk, user_ids)

    def test_an_invalid_api_key(self):
        with self.assertRaises(UsageQueryError):
            self.report(self.user_profile, api_key="not-a-key-id")

    def test_a_range_that_ends_before_it_starts(self):
        with self.assertRaises(UsageQueryError):
            self.report(self.user_profile, start=date(2026, 11, 2), end=date(2026, 11, 1))

    def test_billing_is_a_superusers(self):
        """Only a superuser's report reads the billing, with what Smarter recorded for every account."""
        billing = ProviderBilling(status="not_configured", message="no key", vendor="openai", fetched_at=None)
        with patch("smarter.apps.backoffice.provider.reports.usage.read_billing", return_value=billing) as read:
            report = self.report(self.user_profile, user=self.non_admin_user_profile.pk)
            read.assert_called_once()
            provider, start, end, recorded = read.call_args.args
            self.assertEqual(provider.pk, self.provider.pk)
            self.assertEqual((start, end), (NOVEMBER_START, NOVEMBER_END))
            # every call, whatever the report's filters.
            self.assertEqual(recorded, Decimal("1.40"))
            self.assertEqual(report.billing, billing)
            read.reset_mock()
            self.report(self.staff_user_profile)
            self.report(self.non_admin_user_profile)
            read.assert_not_called()

    def test_unsupported_billing(self):
        """The test Provider's host has no billing api, so a superuser's report says so, without a request."""
        report = self.report(self.user_profile)
        assert report.billing is not None
        self.assertEqual(report.billing.status, "unsupported")
        self.assertAlmostEqual(report.billing.recorded_cost, 1.40)

    def test_recorded_cost(self):
        """Every charge of the range, aggregated or not; nothing before the range's first day."""
        cost = recorded_cost(self.provider, NOVEMBER_START, NOVEMBER_END)
        self.assertEqual(cost, Decimal("1.40"))
        self.assertEqual(recorded_cost(self.provider, date(2026, 10, 1), date(2026, 10, 31)), Decimal("0.50"))

    def test_the_default_range(self):
        """Without a range, a report ends today."""
        report = build_report(self.provider, self.staff_user_profile, ProviderUsageQuery(granularity="month"))
        self.assertGreaterEqual(report.end, date(2026, 12, 10))
        self.assertLess(report.start, report.end)

    def test_unjournaled_charges(self):
        """A charge without a journal key has no user, account, key or source: its breakdowns' rows are unattributed."""
        charge = Charge.objects.create(
            resource_locator=self.provider.record_locator,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            prompt_tokens=5,
            completion_tokens=5,
            total_tokens=10,
            total_cost=Decimal("0.01"),
            model=LUNA,
        )
        self.addCleanup(Charge.objects.filter(pk=charge.pk).delete)
        september = datetime(2026, 9, 15, 12, tzinfo=dt_timezone.utc)
        Charge.objects.filter(pk=charge.pk).update(created_at=september)
        query = {"start": date(2026, 9, 1), "end": date(2026, 9, 30), "api_key": NO_API_KEY}
        report = self.report(self.user_profile, **query)
        self.assertEqual(report.totals.requests, 1)
        self.assertEqual(
            [(user.user_profile_id, user.username) for user in report.users], [(None, UNATTRIBUTED_USERNAME)]
        )
        self.assertEqual([(account.account_id, account.name) for account in report.accounts], [(None, UNATTRIBUTED)])
        self.assertEqual(
            [(source.source, source.name, source.requests) for source in report.sources], [(None, UNATTRIBUTED, 1)]
        )
        # an account administrator can't see whose it was, so it isn't theirs.
        account_report = self.report(self.staff_user_profile, start=date(2026, 9, 1), end=date(2026, 9, 30))
        self.assertEqual(account_report.totals.requests, 0)

    def test_periods_of_days_outside_the_range(self):
        """Days and unpriced requests outside every period are left out."""
        days = {
            date(2026, 11, 2): DayTotals(requests=2, total_tokens=20, cost=Decimal("0.02")),
            date(2026, 12, 2): DayTotals(requests=5, total_tokens=50, cost=Decimal("0.05")),
        }
        unpriced = {date(2026, 11, 2): 1, date(2026, 12, 2): 4}
        periods = periods_of_days(days, unpriced, "month", NOVEMBER_START, NOVEMBER_END)
        self.assertEqual(len(periods), 1)
        self.assertEqual(periods[0].requests, 2)
        self.assertEqual(periods[0].unpriced_requests, 1)
        self.assertAlmostEqual(periods[0].cost, 0.02)

    def test_source_of(self):
        self.assertEqual(source_of(self.guardrail.record_locator), ("guardrail", self.guardrail.pk))
        self.assertEqual(source_of(self.proxy.record_locator), ("proxy", self.proxy.pk))
        self.assertEqual(source_of(self.llmclient.record_locator), ("llmclient", self.llmclient.pk))
        self.assertEqual(source_of(self.provider.record_locator), (None, None))

    def test_source_names(self):
        """Each source's kind and name; a deleted one has no name, and a locator of anything else is left out."""
        deleted = Guardrail.objects.create(
            name=f"test_provider_usage_deleted_{self.hash_suffix}",
            user_profile=self.user_profile,
            **copy.deepcopy(GUARDRAIL_DEFAULTS),
        )
        deleted_locator = deleted.record_locator
        deleted.delete()
        locators = [self.llmclient.record_locator, deleted_locator, self.provider.record_locator]
        names = source_names(locators)
        self.assertEqual(names[self.llmclient.record_locator], ("llmclient", self.llmclient.name))
        self.assertEqual(names[deleted_locator], ("guardrail", ""))
        self.assertNotIn(self.provider.record_locator, names)
