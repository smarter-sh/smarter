"""
Test the usage report of an account's users, :mod:`smarter.apps.core.account.reports.users`.

It covers the list of users, grouped by account, the suggestions of its Account filter, and one user's detail. The users
and their usage come from :class:`~smarter.apps.core.account.tests.account_reports_fixtures.AccountReportsTestBase`.
"""

from datetime import date

from smarter.apps.core.account.api.web.reports.contract import (
    MAX_ACCOUNT_CHOICES,
    AccountChoicesQuery,
    AccountUsersQuery,
    UserDetailQuery,
)
from smarter.apps.core.account.models import Account, Actuals, UserProfile
from smarter.apps.core.account.models.metadata_with_ownership import (
    MetaDataWithOwnershipModel,
)
from smarter.apps.core.account.reports.users import (
    add_actuals,
    build_account_choices,
    build_user_detail,
    build_users_report,
    detail_profile,
    full_name,
    owned_resource_models,
    owned_resources,
    usage_months,
    usage_totals,
    visible_accounts,
    visible_profiles,
)
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.secret.models import Secret
from smarter.lib.reports.periods import UsageQueryError

from .account_reports_fixtures import (
    AUTUMN,
    LAST_LOGIN,
    AccountReportsTestBase,
)


class TestVisibility(AccountReportsTestBase):
    """
    Test which users each role sees in the report.

    A superuser sees everyone, an account administrator the users of their account, and any other user only themselves.
    The detail of a user who isn't visible isn't found.
    """

    def test_a_superuser_sees_everyone(self):
        profiles = visible_profiles(self.user_profile, "all")
        self.assertTrue(profiles.filter(pk=self.other_user_profile.pk).exists())
        accounts = visible_accounts(self.user_profile, "all")
        self.assertTrue(accounts.filter(pk=self.other_account.pk).exists())

    def test_an_administrator_sees_their_account(self):
        profiles = visible_profiles(self.staff_user_profile, "account")
        self.assertTrue(profiles.filter(pk=self.non_admin_user_profile.pk).exists())
        self.assertFalse(profiles.filter(pk=self.other_user_profile.pk).exists())
        accounts = visible_accounts(self.staff_user_profile, "account")
        self.assertEqual(list(accounts), [self.account])

    def test_anyone_else_sees_themselves(self):
        profiles = visible_profiles(self.non_admin_user_profile, "own")
        self.assertEqual(list(profiles), [self.non_admin_user_profile])
        accounts = visible_accounts(self.non_admin_user_profile, "own")
        self.assertEqual(list(accounts), [self.account])

    def test_detail_profile(self):
        """A user's detail is found only for whom the signed-in user may see."""
        found = detail_profile(self.staff_user_profile, self.non_admin_user_profile.pk)
        self.assertEqual(found, self.non_admin_user_profile)
        self.assertIsNone(detail_profile(self.staff_user_profile, self.other_user_profile.pk))
        self.assertIsNone(detail_profile(self.non_admin_user_profile, self.staff_user_profile.pk))
        self.assertEqual(detail_profile(self.user_profile, self.other_user_profile.pk), self.other_user_profile)
        self.assertIsNone(detail_profile(self.user_profile, 999999999))


class TestHelpers(AccountReportsTestBase):
    """
    Test the functions that format a user's full name and add up usage.

    A user who has only one of the names has that one as the full name. The totals are the sum of the actuals that were
    added.
    """

    def test_full_name(self):
        self.non_admin_user.refresh_from_db()
        name = full_name(self.non_admin_user)
        self.assertEqual(name, f"{self.non_admin_user.first_name} {self.non_admin_user.last_name}")

    def test_full_name_without_names(self):
        user = self.non_admin_user
        user.first_name = ""
        user.last_name = "Only"
        self.assertEqual(full_name(user), "Only")
        user.refresh_from_db()

    def test_usage_totals_and_add_actuals(self):
        actuals = Actuals(records=1, prompt_tokens=2, completion_tokens=3, total_tokens=5)
        add_actuals(actuals, Actuals(records=1, total_tokens=1))
        totals = usage_totals(actuals)
        self.assertEqual(totals.requests, 2)
        self.assertEqual(totals.total_tokens, 6)
        self.assertEqual(totals.cost, 0.0)


class TestUsersReport(AccountReportsTestBase):
    """
    Test the list of users with their lifetime usage, grouped into one band per account.

    Each band has the subtotals of its users, and the report the totals of its bands. A superuser may filter the bands
    by a part of an account's company name. An ordinary user's list is only themselves.
    """

    def test_an_administrators_list(self):
        """The list has one band, of the account's users by username, with their lifetime usage and subtotals."""
        report = build_users_report(self.staff_user_profile, AccountUsersQuery())
        self.assertEqual(report.scope, "account")
        self.assertIsNone(report.account)
        self.assertEqual(len(report.accounts), 1)
        band = report.accounts[0]
        self.assertEqual(band.account_id, self.account.pk)
        self.assertEqual(band.company_name, self.account.company_name)
        self.assertTrue(band.is_active)
        usernames = [user.username for user in band.users]
        self.assertEqual(usernames, sorted(usernames))
        self.assertEqual(len(band.users), 4)
        self.assertEqual(report.users, 4)
        by_profile = {user.user_profile_id: user for user in band.users}
        non_admin = by_profile[self.non_admin_user_profile.pk]
        self.assertEqual(non_admin.requests, 6)
        self.assertEqual(non_admin.total_tokens, 1352)
        self.assertAlmostEqual(non_admin.cost, 1.85)
        self.assertEqual(non_admin.last_login, LAST_LOGIN)
        self.assertEqual(non_admin.email, self.non_admin_user.email)
        self.assertTrue(non_admin.full_name)
        self.assertFalse(non_admin.is_account_admin)
        self.assertTrue(by_profile[self.staff_user_profile.pk].is_account_admin)
        self.assertTrue(by_profile[self.user_profile.pk].is_account_admin)
        self.assertFalse(by_profile[self.inactive_user_profile.pk].is_active)
        self.assertEqual(by_profile[self.inactive_user_profile.pk].requests, 0)
        self.assertEqual(band.totals.requests, 7)
        self.assertEqual(band.totals.total_tokens, 1372)
        self.assertAlmostEqual(band.totals.cost, 1.87)
        self.assertEqual(report.totals, band.totals)

    def test_the_bands_foot(self):
        """The users of each band add up to its subtotals, and the bands to the report's totals."""
        query = AccountUsersQuery(account="TestAccount_")
        report = build_users_report(self.user_profile, query)
        requests = 0
        tokens = 0
        for band in report.accounts:
            self.assertEqual(sum(user.requests for user in band.users), band.totals.requests)
            self.assertEqual(sum(user.total_tokens for user in band.users), band.totals.total_tokens)
            requests += band.totals.requests
            tokens += band.totals.total_tokens
        self.assertEqual(requests, report.totals.requests)
        self.assertEqual(tokens, report.totals.total_tokens)

    def test_a_superusers_list_filtered_by_account(self):
        """The Account filter keeps the accounts whose company name contains it, ignoring case."""
        company_name = self.other_account.company_name
        query = AccountUsersQuery(account=company_name.lower())
        report = build_users_report(self.user_profile, query)
        self.assertEqual(report.scope, "all")
        self.assertEqual(report.account, company_name.lower())
        account_ids = [band.account_id for band in report.accounts]
        self.assertEqual(account_ids, [self.other_account.pk])
        self.assertEqual(report.totals.requests, 1)
        self.assertAlmostEqual(report.totals.cost, 1.0)

    def test_a_superuser_sees_both_accounts(self):
        """Without a filter, a superuser's list has every account, here both of the class's."""
        report = build_users_report(self.user_profile, AccountUsersQuery())
        account_ids = [band.account_id for band in report.accounts]
        self.assertIn(self.account.pk, account_ids)
        self.assertIn(self.other_account.pk, account_ids)
        names = [band.company_name for band in report.accounts]
        self.assertEqual(names, sorted(names))

    def test_a_members_list_is_themselves(self):
        report = build_users_report(self.non_admin_user_profile, AccountUsersQuery())
        self.assertEqual(report.scope, "own")
        self.assertEqual(report.users, 1)
        self.assertEqual(report.accounts[0].users[0].user_profile_id, self.non_admin_user_profile.pk)

    def test_no_match(self):
        """An Account filter that matches nothing has no bands, and zero totals."""
        report = build_users_report(self.staff_user_profile, AccountUsersQuery(account="no such company"))
        self.assertEqual(report.accounts, [])
        self.assertEqual(report.users, 0)
        self.assertEqual(report.totals.requests, 0)


class TestAccountChoices(AccountReportsTestBase):
    """
    Test the accounts that the Account filter suggests.

    A superuser is offered every account whose company name contains the text, and an administrator only their own
    account. The number of suggestions is limited.
    """

    def test_a_superusers_choices(self):
        """Any account whose company name contains the text, ignoring case and surrounding spaces."""
        text = self.other_account.company_name[-8:].upper()
        choices = build_account_choices(self.user_profile, AccountChoicesQuery(q=f"  {text} "))
        self.assertEqual(choices.query, text)
        account_ids = [choice.account_id for choice in choices.accounts]
        self.assertEqual(account_ids, [self.other_account.pk])
        self.assertEqual(choices.accounts[0].account_number, self.other_account.account_number)

    def test_an_administrators_choices(self):
        """An administrator is offered only their own account, whatever the text."""
        choices = build_account_choices(self.staff_user_profile, AccountChoicesQuery(q="TestAccount"))
        account_ids = [choice.account_id for choice in choices.accounts]
        self.assertEqual(account_ids, [self.account.pk])
        other = build_account_choices(self.staff_user_profile, AccountChoicesQuery(q=self.other_account.company_name))
        self.assertEqual(other.accounts, [])

    def test_no_text(self):
        """Without text, the first accounts by company name, at most MAX_ACCOUNT_CHOICES."""
        choices = build_account_choices(self.user_profile, AccountChoicesQuery())
        self.assertEqual(choices.query, "")
        self.assertLessEqual(len(choices.accounts), MAX_ACCOUNT_CHOICES)
        self.assertGreater(len(choices.accounts), 0)
        total = Account.objects.count()
        self.assertEqual(len(choices.accounts), min(total, MAX_ACCOUNT_CHOICES))


class TestUserDetail(AccountReportsTestBase):
    """
    Test one user's detail: their identity, their usage by month and in total, and the resources that they own.

    The usage covers a range of dates, by default the last twelve months, and always starts with a whole month. An API
    key is listed without its id, which is the digest of its token.
    """

    def test_the_non_admins_detail(self):
        """The detail has the user, their usage by month, their lifetime usage, and the resources that they own."""
        query = UserDetailQuery(start=date(2026, 9, 1), end=date(2026, 11, 30))
        report = build_user_detail(self.staff_user_profile, self.non_admin_user_profile, query)
        self.assertEqual(report.scope, "account")
        self.assertEqual(report.user_profile_id, self.non_admin_user_profile.pk)
        self.assertEqual(report.username, self.non_admin_user.username)
        self.assertEqual(report.account_id, self.account.pk)
        self.assertEqual(report.company_name, self.account.company_name)
        self.assertEqual(report.last_login, LAST_LOGIN)
        self.assertTrue(report.is_active)
        self.assertFalse(report.is_account_admin)
        self.assertEqual(report.start, date(2026, 9, 1))
        self.assertEqual(report.end, date(2026, 11, 30))
        starts = [month.start for month in report.months]
        self.assertEqual(starts, [date(2026, 9, 1), date(2026, 10, 1), date(2026, 11, 1)])
        ends = [month.end for month in report.months]
        self.assertEqual(ends, [date(2026, 9, 30), date(2026, 10, 31), date(2026, 11, 30)])
        requests = [month.requests for month in report.months]
        self.assertEqual(requests, [3, 1, 2])
        tokens = [month.total_tokens for month in report.months]
        self.assertEqual(tokens, [900, 2, 450])
        self.assertEqual(report.totals.requests, 6)
        self.assertAlmostEqual(report.totals.cost, 1.85)
        self.assertEqual(report.lifetime.requests, 6)
        self.assertEqual(report.lifetime.total_tokens, 1352)
        kinds = [(resource.kind, resource.resource_id) for resource in report.resources]
        self.assertIn(("Secret", self.secret.pk), kinds)
        secret = [resource for resource in report.resources if resource.kind == "Secret"][0]
        self.assertEqual(secret.name, self.secret.name)
        self.assertEqual(secret.requests, 3)
        self.assertEqual(secret.total_tokens, 452)

    def test_an_api_key_has_no_id(self):
        """The primary key of an API key is its token's digest, so the detail leaves it out."""
        query = UserDetailQuery.model_validate(AUTUMN)
        report = build_user_detail(self.staff_user_profile, self.staff_user_profile, query)
        api_keys = [resource for resource in report.resources if resource.kind == "SmarterAuthToken"]
        self.assertEqual(len(api_keys), 1)
        self.assertEqual(api_keys[0].name, self.api_key.name)
        self.assertIsNone(api_keys[0].resource_id)

    def test_a_range_in_the_middle_of_a_month(self):
        """The first month is reported whole; the last ends with the range."""
        query = UserDetailQuery(start=date(2026, 10, 20), end=date(2026, 11, 2))
        report = build_user_detail(self.user_profile, self.non_admin_user_profile, query)
        self.assertEqual(report.scope, "all")
        self.assertEqual(report.start, date(2026, 10, 1))
        self.assertEqual(report.end, date(2026, 11, 2))
        requests = [month.requests for month in report.months]
        self.assertEqual(requests, [1, 1])
        self.assertEqual(report.months[-1].end, date(2026, 11, 2))
        self.assertEqual(report.lifetime.requests, 6)

    def test_the_default_range(self):
        """Without a range, the last 12 months to today."""
        report = build_user_detail(self.user_profile, self.non_admin_user_profile, UserDetailQuery())
        self.assertEqual(len(report.months), 12)
        self.assertEqual(report.months[0].start, report.start)

    def test_a_range_that_ends_before_it_starts(self):
        query = UserDetailQuery(start=date(2026, 11, 2), end=date(2026, 11, 1))
        with self.assertRaises(UsageQueryError):
            build_user_detail(self.user_profile, self.non_admin_user_profile, query)

    def test_usage_months_skips_later_days(self):
        """A day after the range's end isn't counted in its last month."""
        months, actuals = usage_months(self.non_admin_user_profile.record_locator, date(2026, 11, 1), date(2026, 11, 2))
        self.assertEqual(len(months), 1)
        self.assertEqual(months[0].requests, 1)
        self.assertEqual(actuals.records, 1)

    def test_a_user_without_resources(self):
        resources = owned_resources(self.inactive_user_profile)
        self.assertEqual(resources, [])


class TestOwnedResourceModels(AccountReportsTestBase):
    """
    Test the list of models whose rows a user may own, from which a user's detail reads their resources.

    The list is read from the installed models, so the test needs no resource.
    """

    def test_models(self):
        models = owned_resource_models()
        self.assertIn(Secret, models)
        self.assertIn(SmarterAuthToken, models)
        self.assertNotIn(UserProfile, models)
        for model_class in models:
            self.assertTrue(issubclass(model_class, MetaDataWithOwnershipModel))
            self.assertFalse(model_class._meta.abstract)
        names = [model_class.__name__ for model_class in models]
        self.assertEqual(names, sorted(names))
        # ConnectionBase's rows are its children's: each connection is listed once, as its own kind.
        self.assertNotIn("ConnectionBase", names)
        self.assertIn("ApiConnection", names)
        # chat sessions aren't resources that a user built.
        self.assertNotIn("Prompt", names)
