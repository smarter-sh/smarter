"""Test :mod:`smarter.apps.backoffice.dashboard.api.web.reports.urls`: where the account reports are in the web console's api."""

from django.urls import resolve, reverse

from smarter.apps.backoffice.dashboard.api.web.reports.urls import (
    AccountReportsApiWebReverseNames as Names,
)
from smarter.apps.backoffice.dashboard.api.web.reports.views import (
    AccountChoicesView,
    AccountDetailView,
    AccountSummaryView,
    AccountUsersView,
    ClassProgressView,
    ErrorsView,
    FailedRequestsView,
    LatencyView,
    StudentProgressView,
    UserDetailView,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestAccountReportsUrls(SmarterTestBase):
    """The reports' url names and paths."""

    def test_reverse_names(self):
        self.assertEqual(Names.namespace, "api:web:account_reports")
        self.assertEqual(Names.users, "account_users_view")
        self.assertEqual(Names.account_choices, "account_choices_view")
        self.assertEqual(Names.user_detail, "user_detail_view")
        self.assertEqual(Names.account_summary, "account_summary_view")
        self.assertEqual(Names.account_detail, "account_detail_view")
        self.assertEqual(Names.class_progress, "class_progress_view")
        self.assertEqual(Names.student_progress, "student_progress_view")
        self.assertEqual(Names.latency, "latency_view")
        self.assertEqual(Names.errors, "errors_view")
        self.assertEqual(Names.failed_requests, "failed_requests_view")

    def test_urls(self):
        self.assertEqual(reverse(f"{Names.namespace}:{Names.users}"), "/api/web/account/reports/users/")
        self.assertEqual(reverse(f"{Names.namespace}:{Names.account_choices}"), "/api/web/account/reports/accounts/")
        url = reverse(f"{Names.namespace}:{Names.user_detail}", kwargs={"user_profile_id": 7})
        self.assertEqual(url, "/api/web/account/reports/user/7/")
        url = reverse(f"{Names.namespace}:{Names.account_summary}")
        self.assertEqual(url, "/api/web/account/reports/account-summary/")
        url = reverse(f"{Names.namespace}:{Names.account_detail}", kwargs={"account_id": 3})
        self.assertEqual(url, "/api/web/account/reports/account/3/")
        url = reverse(f"{Names.namespace}:{Names.class_progress}")
        self.assertEqual(url, "/api/web/account/reports/class-progress/")
        url = reverse(f"{Names.namespace}:{Names.student_progress}", kwargs={"user_profile_id": 7})
        self.assertEqual(url, "/api/web/account/reports/student-progress/7/")
        self.assertEqual(reverse(f"{Names.namespace}:{Names.latency}"), "/api/web/account/reports/latency/")
        self.assertEqual(reverse(f"{Names.namespace}:{Names.errors}"), "/api/web/account/reports/errors/")
        url = reverse(f"{Names.namespace}:{Names.failed_requests}")
        self.assertEqual(url, "/api/web/account/reports/failed-requests/")

    def test_urls_resolve_to_their_views(self):
        self.assertIs(resolve("/api/web/account/reports/users/").func.view_class, AccountUsersView)  # type: ignore[attr-defined]
        self.assertIs(resolve("/api/web/account/reports/accounts/").func.view_class, AccountChoicesView)  # type: ignore[attr-defined]
        match = resolve("/api/web/account/reports/user/7/")
        self.assertIs(match.func.view_class, UserDetailView)  # type: ignore[attr-defined]
        self.assertEqual(match.kwargs, {"user_profile_id": 7})
        match = resolve("/api/web/account/reports/account-summary/")
        self.assertIs(match.func.view_class, AccountSummaryView)  # type: ignore[attr-defined]
        match = resolve("/api/web/account/reports/account/3/")
        self.assertIs(match.func.view_class, AccountDetailView)  # type: ignore[attr-defined]
        self.assertEqual(match.kwargs, {"account_id": 3})
        match = resolve("/api/web/account/reports/class-progress/")
        self.assertIs(match.func.view_class, ClassProgressView)  # type: ignore[attr-defined]
        match = resolve("/api/web/account/reports/student-progress/7/")
        self.assertIs(match.func.view_class, StudentProgressView)  # type: ignore[attr-defined]
        match = resolve("/api/web/account/reports/latency/")
        self.assertIs(match.func.view_class, LatencyView)  # type: ignore[attr-defined]
        match = resolve("/api/web/account/reports/errors/")
        self.assertIs(match.func.view_class, ErrorsView)  # type: ignore[attr-defined]
        match = resolve("/api/web/account/reports/failed-requests/")
        self.assertIs(match.func.view_class, FailedRequestsView)  # type: ignore[attr-defined]
