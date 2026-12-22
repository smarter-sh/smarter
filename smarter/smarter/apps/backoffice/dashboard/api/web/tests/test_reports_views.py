"""Test the account reports api, :mod:`smarter.apps.backoffice.dashboard.api.web.reports.views`, as the Reports page calls it."""

from http import HTTPStatus

from django.test import Client, RequestFactory
from django.urls import reverse

from smarter.apps.backoffice.dashboard.api.web.reports.urls import (
    AccountReportsApiWebReverseNames as Names,
)
from smarter.apps.backoffice.dashboard.api.web.reports.views import (
    INVALID_FAILED_REQUESTS_QUERY,
    INVALID_PERIODS_RANGE,
    INVALID_PROGRESS_RANGE,
    INVALID_RANGE,
    query_fields,
)
from smarter.apps.core.account.api.web.reports.contract import (
    AccountChoices,
    AccountChoicesQuery,
    AccountDetailReport,
    AccountSummaryReport,
    AccountUsersQuery,
    AccountUsersReport,
    BudgetHistoryReport,
    ClassProgressReport,
    CredentialsReport,
    ErrorsReport,
    FailedRequestsPage,
    LatencyReport,
    StudentProgressReport,
    UserDetailQuery,
    UserDetailReport,
)
from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.account.tests.account_reports_fixtures import (
    AUTUMN,
    AccountReportsTestBase,
)


def users_url() -> str:
    """The url of the user list."""
    retval = reverse(f"{Names.namespace}:{Names.users}")
    return retval


def choices_url() -> str:
    """The url of the account choices."""
    retval = reverse(f"{Names.namespace}:{Names.account_choices}")
    return retval


def detail_url(user_profile_id: int) -> str:
    """The url of a user's detail."""
    retval = reverse(f"{Names.namespace}:{Names.user_detail}", kwargs={"user_profile_id": user_profile_id})
    return retval


def account_detail_url(account_id: int) -> str:
    """The url of an account's detail."""
    retval = reverse(f"{Names.namespace}:{Names.account_detail}", kwargs={"account_id": account_id})
    return retval


def summary_url() -> str:
    """The url of the account summary."""
    retval = reverse(f"{Names.namespace}:{Names.account_summary}")
    return retval


def class_progress_url() -> str:
    """The url of a class's progress."""
    retval = reverse(f"{Names.namespace}:{Names.class_progress}")
    return retval


def student_progress_url(user_profile_id: int) -> str:
    """The url of a student's progress."""
    retval = reverse(f"{Names.namespace}:{Names.student_progress}", kwargs={"user_profile_id": user_profile_id})
    return retval


class TestQueryFields(AccountReportsTestBase):
    """The query string of a report."""

    def test_query_fields(self):
        """A model's fields, by alias, and nothing else; an empty field is left out."""
        request = RequestFactory().get("/", {"account": "Acme", "q": "x", "start": ""})
        self.assertEqual(query_fields(request, AccountUsersQuery), {"account": "Acme"})
        self.assertEqual(query_fields(request, AccountChoicesQuery), {"q": "x"})
        self.assertEqual(query_fields(request, UserDetailQuery), {})


class TestAccountReportsApi(AccountReportsTestBase):
    """Test the api, as the Reports page calls it."""

    def client_for(self, user: User) -> Client:
        """A client signed in as a user, for one test."""
        client = Client()
        client.force_login(user)
        self.addCleanup(client.logout)
        return client

    def test_the_user_list(self):
        """An administrator gets their account's users, banded."""
        response = self.client_for(self.staff_user).get(users_url())
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        data = response.json()
        self.assertIn("accounts", data)
        report = AccountUsersReport.model_validate(data)
        self.assertEqual(report.scope, "account")
        self.assertEqual(report.users, 4)
        self.assertEqual(report.totals.requests, 7)

    def test_the_user_list_filtered(self):
        response = self.client_for(self.admin_user).get(users_url(), {"account": self.other_account.company_name})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        report = AccountUsersReport.model_validate(response.json())
        self.assertEqual(report.scope, "all")
        self.assertEqual([band.account_id for band in report.accounts], [self.other_account.pk])

    def test_the_account_choices(self):
        response = self.client_for(self.admin_user).get(choices_url(), {"q": self.other_account.company_name})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        choices = AccountChoices.model_validate(response.json())
        self.assertEqual([choice.account_id for choice in choices.accounts], [self.other_account.pk])

    def test_a_users_detail(self):
        response = self.client_for(self.staff_user).get(detail_url(self.non_admin_user_profile.pk), AUTUMN)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        data = response.json()
        self.assertIn("userProfileId", data)
        report = UserDetailReport.model_validate(data)
        self.assertEqual(report.totals.requests, 6)
        self.assertEqual(len(report.months), 3)

    def test_a_members_own_detail(self):
        response = self.client_for(self.non_admin_user).get(detail_url(self.non_admin_user_profile.pk), AUTUMN)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        self.assertEqual(response.json()["scope"], "own")

    def test_a_user_who_may_not_be_seen(self):
        """Another account's user, or another member of the account, is not found."""
        staff = self.client_for(self.staff_user)
        response = staff.get(detail_url(self.other_user_profile.pk))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        member = self.client_for(self.non_admin_user)
        response = member.get(detail_url(self.staff_user_profile.pk))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_the_account_summary(self):
        response = self.client_for(self.staff_user).get(summary_url(), {"month": "2026-11"})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        data = response.json()
        self.assertIn("lastActivity", data["accounts"][0])
        report = AccountSummaryReport.model_validate(data)
        self.assertEqual(report.scope, "account")
        self.assertEqual(report.totals.requests, 2)

    def test_an_accounts_detail(self):
        response = self.client_for(self.staff_user).get(account_detail_url(self.account.pk), AUTUMN)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        data = response.json()
        self.assertIn("pendingDeployments", data)
        report = AccountDetailReport.model_validate(data)
        self.assertEqual(report.scope, "account")
        self.assertEqual(report.users, 4)
        self.assertEqual(report.totals.requests, 4)

    def test_an_account_that_may_not_be_seen(self):
        """Another account, for an administrator, or their own, for a member, is not found."""
        response = self.client_for(self.staff_user).get(account_detail_url(self.other_account.pk))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        response = self.client_for(self.non_admin_user).get(account_detail_url(self.account.pk))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def list_the_members(self) -> None:
        """Have the class's report list the non-admin and the staff user, who are unit tests' until then."""
        members = UserProfile.objects.filter(pk__in=[self.non_admin_user_profile.pk, self.staff_user_profile.pk])
        members.update(is_test=False)
        self.addCleanup(members.update, is_test=True)

    def test_a_classes_progress(self):
        """An administrator gets their own account's students, and its administrators if they ask."""
        self.list_the_members()
        client = self.client_for(self.staff_user)
        response = client.get(class_progress_url())
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        data = response.json()
        self.assertIn("notStarted", data["totals"])
        report = ClassProgressReport.model_validate(data)
        self.assertEqual(report.account_id, self.account.pk)
        self.assertEqual([row.user_profile_id for row in report.students], [self.non_admin_user_profile.pk])
        query = {"account": str(self.account.pk), "includeAdministrators": "true", "granularity": "week"}
        response = client.get(class_progress_url(), query)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        report = ClassProgressReport.model_validate(response.json())
        self.assertEqual(report.granularity, "week")
        self.assertEqual(report.totals.students, 2)

    def test_a_class_that_may_not_be_seen(self):
        for user in (self.staff_user, self.non_admin_user):
            response = self.client_for(user).get(class_progress_url(), {"account": self.other_account.pk})
            self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_a_students_progress(self):
        """The student themself, and their administrator, may read it; a classmate and another account may not."""
        url = student_progress_url(self.non_admin_user_profile.pk)
        for user in (self.non_admin_user, self.staff_user, self.admin_user):
            response = self.client_for(user).get(url)
            self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
            report = StudentProgressReport.model_validate(response.json())
            self.assertEqual(report.student.user_profile_id, self.non_admin_user_profile.pk)
        response = self.client_for(self.other_user).get(url)
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        response = self.client_for(self.non_admin_user).get(student_progress_url(self.staff_user_profile.pk))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_invalid_progress_queries(self):
        client = self.client_for(self.staff_user)
        urls = (class_progress_url(), student_progress_url(self.non_admin_user_profile.pk))
        for url in urls:
            response = client.get(url, {"granularity": "month"})
            self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, url)
            response = client.get(url, {"start": "2026-11-02", "end": "2026-11-01"})
            self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, url)
            self.assertEqual(response.json(), {"error": INVALID_PROGRESS_RANGE})

    def test_invalid_queries(self):
        client = self.client_for(self.admin_user)
        too_long = "x" * 256
        response = client.get(users_url(), {"account": too_long})
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        self.assertIn("error", response.json())
        response = client.get(choices_url(), {"q": too_long})
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        for month in ("2026-13", "November", "2026-1"):
            response = client.get(summary_url(), {"month": month})
            self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, month)
        url = detail_url(self.non_admin_user_profile.pk)
        response = client.get(url, {"start": "yesterday"})
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        url = account_detail_url(self.account.pk)
        response = client.get(url, {"end": "today"})
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)

    def test_ranges_that_cant_be_reported(self):
        """A range that ends before it starts, or is too long, gets one fixed message, never the exception's own."""
        client = self.client_for(self.admin_user)
        urls = (detail_url(self.non_admin_user_profile.pk), account_detail_url(self.account.pk))
        ranges = (
            {"start": "2026-11-02", "end": "2026-11-01"},
            {"start": "1900-01-01", "end": "2026-11-01"},
        )
        for url in urls:
            for query in ranges:
                response = client.get(url, query)
                self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, (url, query))
                self.assertEqual(response.json(), {"error": INVALID_RANGE})

    def test_signed_out(self):
        """Signed out, the api redirects to sign in, or refuses."""
        urls = (
            users_url(),
            choices_url(),
            detail_url(self.non_admin_user_profile.pk),
            summary_url(),
            account_detail_url(self.account.pk),
            class_progress_url(),
            student_progress_url(self.non_admin_user_profile.pk),
        )
        for url in urls:
            response = Client().get(url)
            self.assertIn(response.status_code, (HTTPStatus.FOUND, HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN))

    def test_the_budget_history(self):
        url = reverse(f"{Names.namespace}:{Names.budget_history}")
        self.assertEqual(url, "/api/web/account/reports/budget-history/")
        response = self.client_for(self.staff_user).get(url)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        report = BudgetHistoryReport.model_validate(response.json())
        self.assertEqual(report.scope, "account")

    def test_the_credentials(self):
        url = reverse(f"{Names.namespace}:{Names.credentials}")
        self.assertEqual(url, "/api/web/account/reports/credentials/")
        response = self.client_for(self.non_admin_user).get(url)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        report = CredentialsReport.model_validate(response.json())
        self.assertEqual([row.name for row in report.credentials], [self.secret.name])

    def test_the_latency(self):
        url = reverse(f"{Names.namespace}:{Names.latency}")
        client = self.client_for(self.staff_user)
        response = client.get(url, {"kind": "commands", "granularity": "week"})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        report = LatencyReport.model_validate(response.json())
        self.assertEqual((report.scope, report.kind, report.granularity), ("account", "commands", "week"))
        self.assertIn("medianMs", response.json()["totals"])
        self.assertEqual(client.get(url, {"kind": "both"}).status_code, HTTPStatus.BAD_REQUEST)
        response = client.get(url, {"start": "2026-11-02", "end": "2026-11-01"})
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        self.assertEqual(response.json(), {"error": INVALID_PERIODS_RANGE})

    def test_the_errors(self):
        url = reverse(f"{Names.namespace}:{Names.errors}")
        client = self.client_for(self.staff_user)
        response = client.get(url, {"kind": "commands", "granularity": "month"})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        report = ErrorsReport.model_validate(response.json())
        self.assertEqual((report.scope, report.kind, report.granularity), ("account", "commands", "month"))
        self.assertIn("signIn", response.json()["totals"])
        self.assertEqual(client.get(url, {"kind": "some"}).status_code, HTTPStatus.BAD_REQUEST)
        response = client.get(url, {"start": "2026-11-02", "end": "2026-11-01"})
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        self.assertEqual(response.json(), {"error": INVALID_PERIODS_RANGE})

    def test_the_failed_requests(self):
        url = reverse(f"{Names.namespace}:{Names.failed_requests}")
        client = self.client_for(self.non_admin_user)
        response = client.get(url, {"group": "sign_in", "limit": "5"})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        page = FailedRequestsPage.model_validate(response.json())
        self.assertEqual((page.scope, page.next_cursor), ("own", None))
        for query in ({"group": "other"}, {"limit": "0"}, {"limit": "100000"}):
            self.assertEqual(client.get(url, query).status_code, HTTPStatus.BAD_REQUEST, query)
        for query in ({"before": "nonsense"}, {"start": "2026-11-02", "end": "2026-11-01"}):
            response = client.get(url, query)
            self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, query)
            self.assertEqual(response.json(), {"error": INVALID_FAILED_REQUESTS_QUERY})

    def test_budgets_and_credentials_are_for_signed_in_users(self):
        names = (Names.budget_history, Names.credentials, Names.latency, Names.errors, Names.failed_requests)
        for name in names:
            response = Client().get(reverse(f"{Names.namespace}:{name}"))
            self.assertNotEqual(response.status_code, HTTPStatus.OK)
