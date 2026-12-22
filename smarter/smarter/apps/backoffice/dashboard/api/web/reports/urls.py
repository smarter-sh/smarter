"""
URL configuration for the account reports in the web console's api.

These are mounted at ``/api/web/account/reports/``, from :mod:`smarter.apps.backoffice.api.web.urls`, under the
namespace ``api:web:account_reports``, and the Reports page's Users reports call them:

- ``users/``: the user list, banded by account.
- ``accounts/``: the accounts that the user list's Account filter suggests.
- ``user/<user profile id>/``: a user's detail.
- ``account-summary/``: the account summary, one row per account.
- ``account/<account id>/``: an account's detail.
- ``class-progress/``: an account as a class, one row per student.
- ``student-progress/<user profile id>/``: one student's progress.
- ``budget-history/``: every budget's spending in its last billing periods.
- ``credentials/``: every Secret and Smarter API key, with its last use and expiry.
- ``latency/``: how long requests took, and the slowest of them.
- ``errors/``: the requests that failed, by period, command, user and account.
- ``failed-requests/``: those requests one by one, a page at a time.

See :mod:`smarter.apps.backoffice.dashboard.api.web.reports.views`. A new report is a new path here, beside the others.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.backoffice.dashboard.api.web.reports.views import (
    AccountChoicesView,
    AccountDetailView,
    AccountSummaryView,
    AccountUsersView,
    BudgetHistoryView,
    ClassProgressView,
    CredentialsView,
    ErrorsView,
    FailedRequestsView,
    LatencyView,
    StudentProgressView,
    UserDetailView,
)
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case

namespace = "account_reports"
"""The url namespace of the account reports, from the web console's api: ``api:web:account_reports``."""

app_name = namespace


class AccountReportsApiWebReverseNames:
    """
    Reverse view names for the account reports in the web console's api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(
            f"{AccountReportsApiWebReverseNames.namespace}:{AccountReportsApiWebReverseNames.user_detail}",
            kwargs={"user_profile_id": user_profile.pk},
        )
    """

    namespace = f"{path_namespace}:{namespace}"

    users = to_snake_case(AccountUsersView.__name__)
    account_choices = to_snake_case(AccountChoicesView.__name__)
    user_detail = to_snake_case(UserDetailView.__name__)
    account_summary = to_snake_case(AccountSummaryView.__name__)
    account_detail = to_snake_case(AccountDetailView.__name__)
    class_progress = to_snake_case(ClassProgressView.__name__)
    student_progress = to_snake_case(StudentProgressView.__name__)
    budget_history = to_snake_case(BudgetHistoryView.__name__)
    credentials = to_snake_case(CredentialsView.__name__)
    latency = to_snake_case(LatencyView.__name__)
    errors = to_snake_case(ErrorsView.__name__)
    failed_requests = to_snake_case(FailedRequestsView.__name__)


urlpatterns = [
    path("users/", AccountUsersView.as_view(), name=AccountReportsApiWebReverseNames.users),
    path("accounts/", AccountChoicesView.as_view(), name=AccountReportsApiWebReverseNames.account_choices),
    path(
        "user/<int:user_profile_id>/",
        UserDetailView.as_view(),
        name=AccountReportsApiWebReverseNames.user_detail,
    ),
    path(
        "account-summary/",
        AccountSummaryView.as_view(),
        name=AccountReportsApiWebReverseNames.account_summary,
    ),
    path(
        "account/<int:account_id>/",
        AccountDetailView.as_view(),
        name=AccountReportsApiWebReverseNames.account_detail,
    ),
    path("class-progress/", ClassProgressView.as_view(), name=AccountReportsApiWebReverseNames.class_progress),
    path(
        "student-progress/<int:user_profile_id>/",
        StudentProgressView.as_view(),
        name=AccountReportsApiWebReverseNames.student_progress,
    ),
    path("budget-history/", BudgetHistoryView.as_view(), name=AccountReportsApiWebReverseNames.budget_history),
    path("credentials/", CredentialsView.as_view(), name=AccountReportsApiWebReverseNames.credentials),
    path("latency/", LatencyView.as_view(), name=AccountReportsApiWebReverseNames.latency),
    path("errors/", ErrorsView.as_view(), name=AccountReportsApiWebReverseNames.errors),
    path("failed-requests/", FailedRequestsView.as_view(), name=AccountReportsApiWebReverseNames.failed_requests),
]
