"""
The URLs of the account app's endpoints in the web console's api, mounted at ``/api/web/account/``.

- **Signing in**: ``login/``, ``logout/``, ``register/``, ``activate/``, ``activation-resend/``,
  ``password-reset-request/`` and ``password-reset/``. See :mod:`smarter.apps.core.account.api.web.views`.
- **The user menu**: ``profile-image/``, ``data-export/`` and ``user-profiles/``.
- **The Account page**: ``account-editor/``, ``shared-in-use/`` and ``sharing-map/``. The Add New Account page also
  calls ``sharing-map/``, and has ``new-accounts/`` and ``regions/`` of its own.
- **The Users page**: ``user-editor/``, ``user-accounts/``, ``user-permission-map/`` and ``find-users/``. The Add New
  User page has ``new-users/``.
- **All of these account and user pages**: ``administered-accounts/``, which finds accounts as the user types.
- **The Budget list page**: ``budget/listview/`` and ``budget/delete/``. See
  :mod:`smarter.apps.core.account.views.budget.listview`.

The endpoints are part of Smarter's Django-React integration: the web console calls them with the browser's Django
session and CSRF token. See :mod:`smarter.apps.backoffice.api.web`, and
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.core.account.const import namespace
from smarter.apps.core.account.views.budget.listview import (
    BudgetListApiDeleteView,
    BudgetListApiView,
)
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case

from .account_editor import (
    AccountEditorView,
    SharedInUseView,
)
from .administered_accounts import (
    AdministeredAccountsView,
)
from .data_export import (
    DataExportDetailView,
    DataExportView,
)
from .new_accounts import NewAccountsView
from .new_users import NewUsersView
from .profile_image import ProfileImageView
from .regions import RegionsView
from .sharing_map import SharingMapView
from .user_accounts import UserAccountsView
from .user_editor import FindUsersView, UserEditorView
from .user_permission_map import UserPermissionMapView
from .user_profiles import (
    UserProfileSelectView,
    UserProfilesView,
)
from .views import (
    ActivateApiView,
    ActivationResendApiView,
    PasswordResetApiView,
    PasswordResetRequestApiView,
    SignInApiView,
    SignOutApiView,
    SignUpApiView,
)

app_name = namespace


class AccountApiWebReverseNames:
    """
    The names of the URL patterns of the account app's endpoints in the web console's api.

    Code that needs the URL of an endpoint passes one of these names to :func:`~smarter.lib.django.shortcuts.reverse`,
    together with ``namespace``, instead of writing the path itself. Each name is derived from its view's class name.
    The names that start with ``budget_`` are the Budget list page's endpoints.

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
    # the user menu's: see smarter.apps.core.account.api.web.profile_image, data_export and user_profiles.
    path("profile-image/", ProfileImageView.as_view(), name=AccountApiWebReverseNames.profile_image),
    path("data-export/", DataExportView.as_view(), name=AccountApiWebReverseNames.data_export),
    path(
        "data-export/<int:export_id>/",
        DataExportDetailView.as_view(),
        name=AccountApiWebReverseNames.data_export_detail,
    ),
    # the Account page's: see smarter.apps.core.account.api.web.account_editor.
    path("account-editor/", AccountEditorView.as_view(), name=AccountApiWebReverseNames.account_editor),
    path("shared-in-use/", SharedInUseView.as_view(), name=AccountApiWebReverseNames.shared_in_use),
    # the Add New Account page's too: see smarter.apps.core.account.api.web.sharing_map.
    path("sharing-map/", SharingMapView.as_view(), name=AccountApiWebReverseNames.sharing_map),
    # the Users page's: see smarter.apps.core.account.api.web.user_editor, user_accounts and user_permission_map.
    path("user-editor/", UserEditorView.as_view(), name=AccountApiWebReverseNames.user_editor),
    path("user-accounts/", UserAccountsView.as_view(), name=AccountApiWebReverseNames.user_accounts),
    path(
        "user-permission-map/",
        UserPermissionMapView.as_view(),
        name=AccountApiWebReverseNames.user_permission_map,
    ),
    path("find-users/", FindUsersView.as_view(), name=AccountApiWebReverseNames.find_users),
    # the accounts that the pages above and below suggest: see smarter.apps.core.account.api.web.administered_accounts.
    path(
        "administered-accounts/",
        AdministeredAccountsView.as_view(),
        name=AccountApiWebReverseNames.administered_accounts,
    ),
    # the Add New Account page's: see smarter.apps.core.account.api.web.new_accounts.
    path("new-accounts/", NewAccountsView.as_view(), name=AccountApiWebReverseNames.new_accounts),
    path("regions/", RegionsView.as_view(), name=AccountApiWebReverseNames.regions),
    # the Add New User page's: see smarter.apps.core.account.api.web.new_users.
    path("new-users/", NewUsersView.as_view(), name=AccountApiWebReverseNames.new_users),
    path("user-profiles/", UserProfilesView.as_view(), name=AccountApiWebReverseNames.user_profiles),
    path(
        "user-profiles/select/",
        UserProfileSelectView.as_view(),
        name=AccountApiWebReverseNames.user_profile_select,
    ),
    path("budget/listview/", BudgetListApiView.as_view(), name=AccountApiWebReverseNames.budget_listview),
    path(
        "budget/delete/<int:budget_id>/",
        BudgetListApiDeleteView.as_view(),
        name=AccountApiWebReverseNames.budget_delete,
    ),
]
