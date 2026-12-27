"""
The URLs of the account REST api, which :mod:`smarter.apps.backoffice.api.v1.urls` mounts at ``/api/v1/accounts/``.

- **For superusers**: accounts (``/`` and ``<account_id>/``), their users (``users/``), contacts (``contacts/``) and
  user profiles (``user-profiles/``), each as a list and by id, and ``batch-create-users/``, which creates the users
  of an account in one request.
- **For every authenticated user, about themselves**: ``usage/``, the user's token usage, and ``data-exports/``, the
  exports of the user's own data.

The views are in :mod:`smarter.apps.core.account.api.v1.views`. The web console has an api of its own for managing
accounts and users, whose URLs are in :mod:`smarter.apps.core.account.api.web.urls`.
"""

from django.urls import path

from smarter.common.utils import to_snake_case

from .const import namespace
from .views.account import AccountListView, AccountView
from .views.account_contact import AccountContactListView, AccountContactView
from .views.batch_create_users import BatchCreateUsersView
from .views.data_export import DataExportListView, DataExportView
from .views.usage import TokenUsageView
from .views.user import UserListView, UserView
from .views.user_profile import UserProfileListView, UserProfileView

app_name = namespace


class AccountAPINamespaces:
    """
    The names of the URL patterns of the account REST api.

    Code that needs the URL of an endpoint passes one of these names to :func:`~smarter.lib.django.shortcuts.reverse`,
    together with the namespaces under which the api is mounted, instead of writing the path itself. Each name is
    derived from its view's class name: ``AccountListView`` becomes ``account_list_view``.
    """

    account_view = to_snake_case(AccountView.__name__)
    account_list_view = to_snake_case(AccountListView.__name__)
    user_list_view = to_snake_case(UserListView.__name__)
    user_view = to_snake_case(UserView.__name__)
    account_contact_list_view = to_snake_case(AccountContactListView.__name__)
    account_contact_view = to_snake_case(AccountContactView.__name__)
    batch_create_users = to_snake_case(BatchCreateUsersView.__name__)
    user_profile_list_view = to_snake_case(UserProfileListView.__name__)
    user_profile_view = to_snake_case(UserProfileView.__name__)
    token_usage_view = to_snake_case(TokenUsageView.__name__)
    data_export_list_view = to_snake_case(DataExportListView.__name__)
    data_export_view = to_snake_case(DataExportView.__name__)


urlpatterns = [
    path("", AccountListView.as_view(), name=AccountAPINamespaces.account_list_view),
    # account
    # -----------------------------------------------------------------------
    path("<int:account_id>/", AccountView.as_view(), name=AccountAPINamespaces.account_view),
    # account users
    # -----------------------------------------------------------------------
    path(
        "users/",
        UserListView.as_view(),
        name=AccountAPINamespaces.user_list_view,
    ),
    path(
        "users/<int:user_id>/",
        UserView.as_view(),
        name=AccountAPINamespaces.user_view,
    ),
    path(
        "contacts/",
        AccountContactListView.as_view(),
        name=AccountAPINamespaces.account_contact_list_view,
    ),
    path(
        "contacts/<int:account_contact_id>/",
        AccountContactView.as_view(),
        name=AccountAPINamespaces.account_contact_view,
    ),
    path(
        "batch-create-users/",
        BatchCreateUsersView.as_view(),
        name=AccountAPINamespaces.batch_create_users,
    ),
    path(
        "user-profiles/",
        UserProfileListView.as_view(),
        name=AccountAPINamespaces.user_profile_list_view,
    ),
    path(
        "user-profiles/<int:user_profile_id>/",
        UserProfileView.as_view(),
        name=AccountAPINamespaces.user_profile_view,
    ),
    # the user's own token usage and data exports
    # -----------------------------------------------------------------------
    path("usage/", TokenUsageView.as_view(), name=AccountAPINamespaces.token_usage_view),
    path("data-exports/", DataExportListView.as_view(), name=AccountAPINamespaces.data_export_list_view),
    path(
        "data-exports/<int:export_id>/",
        DataExportView.as_view(),
        name=AccountAPINamespaces.data_export_view,
    ),
]
