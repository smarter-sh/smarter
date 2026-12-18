"""
URL configuration for the Account app's endpoints in the web console's api.

These are mounted at ``/api/web/account/``. The Budget list page's React app calls the ones under
``/api/web/account/budget/``, the Apply page the ones under ``/api/web/account/repository-apply/``, the
Account and Users pages ``/api/web/account/account-editor/``, ``/api/web/account/shared-in-use/``,
``/api/web/account/sharing-map/``, ``/api/web/account/user-editor/``,
``/api/web/account/user-accounts/``, ``/api/web/account/user-permission-map/`` and
``/api/web/account/find-users/``, the pages that add accounts and users ``/api/web/account/new-accounts/`` and
``/api/web/account/new-users/``, all four ``/api/web/account/administered-accounts/`` and
``/api/web/account/regions/``, the Reports
page's Users reports the ones under ``/api/web/account/reports/``, and the
single-page console calls the others, which sign in and out, sign
up, activate an account and reset a password. See :mod:`smarter.apps.api.web`, :mod:`smarter.apps.account.views.budget.listview`
and :mod:`smarter.apps.account.api.web.views`.

These endpoints are part of Smarter's Django-React integration. The Django view that renders a
console page reverses their urls and passes them to the page's React app, in the attributes of
its root element, and the app calls them with the browser's Django session and CSRF token. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import include, path

from smarter.apps.account.api.web.account_editor import (
    AccountEditorView,
    SharedInUseView,
)
from smarter.apps.account.api.web.administered_accounts import (
    AdministeredAccountsView,
)
from smarter.apps.account.api.web.data_export import (
    DataExportDetailView,
    DataExportView,
)
from smarter.apps.account.api.web.new_accounts import NewAccountsView
from smarter.apps.account.api.web.new_users import NewUsersView
from smarter.apps.account.api.web.profile_image import ProfileImageView
from smarter.apps.account.api.web.regions import RegionsView
from smarter.apps.account.api.web.reports import urls as reports_web_urls
from smarter.apps.account.api.web.repository_apply import (
    RepositoryApplyDetailView,
    RepositoryApplyView,
)
from smarter.apps.account.api.web.sharing_map import SharingMapView
from smarter.apps.account.api.web.user_accounts import UserAccountsView
from smarter.apps.account.api.web.user_editor import FindUsersView, UserEditorView
from smarter.apps.account.api.web.user_permission_map import UserPermissionMapView
from smarter.apps.account.api.web.user_profiles import (
    UserProfileSelectView,
    UserProfilesView,
)
from smarter.apps.account.api.web.views import (
    ActivateApiView,
    ActivationResendApiView,
    PasswordResetApiView,
    PasswordResetRequestApiView,
    SignInApiView,
    SignOutApiView,
    SignUpApiView,
)
from smarter.apps.account.const import namespace
from smarter.apps.account.views.budget.listview import (
    BudgetListApiDeleteView,
    BudgetListApiView,
)
from smarter.apps.api.web.const import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace as reports_namespace

app_name = namespace


class AccountApiWebReverseNames:
    """
    Reverse view names for the Account app's endpoints in the web console's api.

    The ``budget_`` names are the Budget list page's endpoints.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(AccountApiWebReverseNames.namespace, AccountApiWebReverseNames.budget_listview)
    """

    namespace = f"{path_namespace}:{namespace}"

    budget_listview = to_snake_case(BudgetListApiView.__name__)
    budget_delete = to_snake_case(BudgetListApiDeleteView.__name__)
    sign_in = to_snake_case(SignInApiView.__name__)
    sign_out = to_snake_case(SignOutApiView.__name__)
    sign_up = to_snake_case(SignUpApiView.__name__)
    activate = to_snake_case(ActivateApiView.__name__)
    activation_resend = to_snake_case(ActivationResendApiView.__name__)
    password_reset_request = to_snake_case(PasswordResetRequestApiView.__name__)
    password_reset = to_snake_case(PasswordResetApiView.__name__)
    profile_image = to_snake_case(ProfileImageView.__name__)
    data_export = to_snake_case(DataExportView.__name__)
    data_export_detail = to_snake_case(DataExportDetailView.__name__)
    repository_apply = to_snake_case(RepositoryApplyView.__name__)
    repository_apply_detail = to_snake_case(RepositoryApplyDetailView.__name__)
    account_editor = to_snake_case(AccountEditorView.__name__)
    shared_in_use = to_snake_case(SharedInUseView.__name__)
    sharing_map = to_snake_case(SharingMapView.__name__)
    user_editor = to_snake_case(UserEditorView.__name__)
    user_accounts = to_snake_case(UserAccountsView.__name__)
    user_permission_map = to_snake_case(UserPermissionMapView.__name__)
    find_users = to_snake_case(FindUsersView.__name__)
    administered_accounts = to_snake_case(AdministeredAccountsView.__name__)
    new_accounts = to_snake_case(NewAccountsView.__name__)
    new_users = to_snake_case(NewUsersView.__name__)
    regions = to_snake_case(RegionsView.__name__)
    user_profiles = to_snake_case(UserProfilesView.__name__)
    user_profile_select = to_snake_case(UserProfileSelectView.__name__)


urlpatterns = [
    path("login/", SignInApiView.as_view(), name=AccountApiWebReverseNames.sign_in),
    path("logout/", SignOutApiView.as_view(), name=AccountApiWebReverseNames.sign_out),
    path("register/", SignUpApiView.as_view(), name=AccountApiWebReverseNames.sign_up),
    path("activate/<uidb64>/<token>/", ActivateApiView.as_view(), name=AccountApiWebReverseNames.activate),
    path(
        "activation-resend/",
        ActivationResendApiView.as_view(),
        name=AccountApiWebReverseNames.activation_resend,
    ),
    path(
        "password-reset-request/",
        PasswordResetRequestApiView.as_view(),
        name=AccountApiWebReverseNames.password_reset_request,
    ),
    path(
        "password-reset/<uidb64>/<token>/",
        PasswordResetApiView.as_view(),
        name=AccountApiWebReverseNames.password_reset,
    ),
    # the user menu's: see smarter.apps.account.api.web.profile_image, data_export and user_profiles.
    path("profile-image/", ProfileImageView.as_view(), name=AccountApiWebReverseNames.profile_image),
    path("data-export/", DataExportView.as_view(), name=AccountApiWebReverseNames.data_export),
    path(
        "data-export/<int:export_id>/",
        DataExportDetailView.as_view(),
        name=AccountApiWebReverseNames.data_export_detail,
    ),
    # the Apply page's batch apply of a GitHub repository: see smarter.apps.account.api.web.repository_apply.
    path("repository-apply/", RepositoryApplyView.as_view(), name=AccountApiWebReverseNames.repository_apply),
    path(
        "repository-apply/<int:run_id>/",
        RepositoryApplyDetailView.as_view(),
        name=AccountApiWebReverseNames.repository_apply_detail,
    ),
    # the Account page's: see smarter.apps.account.api.web.account_editor.
    path("account-editor/", AccountEditorView.as_view(), name=AccountApiWebReverseNames.account_editor),
    path("shared-in-use/", SharedInUseView.as_view(), name=AccountApiWebReverseNames.shared_in_use),
    # the Add New Account page's too: see smarter.apps.account.api.web.sharing_map.
    path("sharing-map/", SharingMapView.as_view(), name=AccountApiWebReverseNames.sharing_map),
    # the Users page's: see smarter.apps.account.api.web.user_editor, user_accounts and user_permission_map.
    path("user-editor/", UserEditorView.as_view(), name=AccountApiWebReverseNames.user_editor),
    path("user-accounts/", UserAccountsView.as_view(), name=AccountApiWebReverseNames.user_accounts),
    path(
        "user-permission-map/",
        UserPermissionMapView.as_view(),
        name=AccountApiWebReverseNames.user_permission_map,
    ),
    path("find-users/", FindUsersView.as_view(), name=AccountApiWebReverseNames.find_users),
    # the accounts that the pages above and below suggest: see smarter.apps.account.api.web.administered_accounts.
    path(
        "administered-accounts/",
        AdministeredAccountsView.as_view(),
        name=AccountApiWebReverseNames.administered_accounts,
    ),
    # the Add New Account page's: see smarter.apps.account.api.web.new_accounts.
    path("new-accounts/", NewAccountsView.as_view(), name=AccountApiWebReverseNames.new_accounts),
    path("regions/", RegionsView.as_view(), name=AccountApiWebReverseNames.regions),
    # the Add New User page's: see smarter.apps.account.api.web.new_users.
    path("new-users/", NewUsersView.as_view(), name=AccountApiWebReverseNames.new_users),
    path("user-profiles/", UserProfilesView.as_view(), name=AccountApiWebReverseNames.user_profiles),
    path(
        "user-profiles/select/",
        UserProfileSelectView.as_view(),
        name=AccountApiWebReverseNames.user_profile_select,
    ),
    # the Reports page's Users reports: see smarter.apps.account.api.web.reports.
    path(f"{reports_namespace}/", include(reports_web_urls, namespace=reports_namespace)),
    path("budget/listview/", BudgetListApiView.as_view(), name=AccountApiWebReverseNames.budget_listview),
    path(
        "budget/delete/<int:budget_id>/",
        BudgetListApiDeleteView.as_view(),
        name=AccountApiWebReverseNames.budget_delete,
    ),
]
