"""
The URLs of the Account app's pages in the web console, under ``/account/``.

- ``/account/``, ``/account/add/``, ``/account/users/`` and ``/account/users/add/``: the pages on which an administrator
  edits and adds accounts and users.
- ``/account/activate/<uidb64>/<token>/``, ``/account/inactive/`` and ``/account/already-associated/``: the pages of the
  sign-up and social sign-in flows.
- ``/account/unsubscribe/<token>/``: the page that the footer of every contact email links to.
- ``/account/email/welcome/<first_name>/`` and ``/account/email/slack-invitation/<first_name>/``: previews of the two
  contact emails. They are mounted only in the local environment.
"""

from django.urls import path

from smarter.apps.core.platform.console.app import ConsoleAppView
from smarter.common.conf import smarter_settings
from smarter.common.const import SmarterEnvironments
from smarter.common.utils import to_snake_case
from smarter.lib import logging

from .auth.password_reset import PASSWORD_RESET_LINK_NAME
from .const import namespace
from .views.add_accounts import AddAccountsView
from .views.add_users import AddUsersView
from .views.edit_account import EditAccountView
from .views.edit_users import EditUsersView
from .views.email import (
    EmailSlackInvitationView,
    EmailWelcomeView,
)
from .views.unsubscribe import AccountUnsubscribeView

logger = logging.getSmarterLogger(__name__)


class AccountReverseNames:
    """
    The names of the URL patterns of the Account app.

    Code that needs the URL of a page passes one of these names, with ``namespace``, to
    :func:`~smarter.lib.django.shortcuts.reverse`, instead of writing the path. A template reverses the same name as
    ``account:<name>``::

        <a href="{% url 'account:account_inactive' %}">Account inactive</a>

    The lower-case attributes are named after their view classes. The upper-case ones predate that convention. Two of
    them, ``ACCOUNT_PASSWORD_RESET_REQUEST`` and ``PASSWORD_RESET_LINK``, name patterns that are not in this module: the
    sign-in, sign-out, registration and password URLs are mounted at the root of the console's urlconf,
    :mod:`smarter.urls.console`, and are reversed without the namespace.

    The inactive account, already associated and activation pages are the single-page console's
    (:class:`~smarter.apps.core.platform.console.app.ConsoleAppView`). They keep their names, which the
    social sign-in pipeline and the activation email reverse.
    """

    namespace = namespace

    ACCOUNT_ALREADY_ASSOCIATED = "account_already_associated"
    ACCOUNT_ACTIVATE = "account_activate"
    ACCOUNT_INACTIVE = "account_inactive"
    ACCOUNT_PASSWORD_RESET_REQUEST = "account_password_reset_request"
    PASSWORD_RESET_LINK = PASSWORD_RESET_LINK_NAME

    account = to_snake_case(EditAccountView.__name__)
    users = to_snake_case(EditUsersView.__name__)
    add_accounts = to_snake_case(AddAccountsView.__name__)
    add_users = to_snake_case(AddUsersView.__name__)
    unsubscribe = to_snake_case(AccountUnsubscribeView.__name__)
    email_welcome = to_snake_case(EmailWelcomeView.__name__)
    email_slack_invitation = to_snake_case(EmailSlackInvitationView.__name__)


app_name = namespace
urlpatterns = [
    # the pages of the single-page console. See smarter.apps.core.platform.console.app.
    path("already-associated/", ConsoleAppView.as_view(), name=AccountReverseNames.ACCOUNT_ALREADY_ASSOCIATED),
    path("inactive/", ConsoleAppView.as_view(), name=AccountReverseNames.ACCOUNT_INACTIVE),
    path("activate/<uidb64>/<token>/", ConsoleAppView.as_view(), name=AccountReverseNames.ACCOUNT_ACTIVATE),
    path("", EditAccountView.as_view(), name=AccountReverseNames.account),
    path("users/", EditUsersView.as_view(), name=AccountReverseNames.users),
    path("add/", AddAccountsView.as_view(), name=AccountReverseNames.add_accounts),
    path("users/add/", AddUsersView.as_view(), name=AccountReverseNames.add_users),
    path("unsubscribe/<str:token>/", AccountUnsubscribeView.as_view(), name=AccountReverseNames.unsubscribe),
]

if smarter_settings.environment == SmarterEnvironments.LOCAL:
    urlpatterns += [
        path("email/welcome/<first_name>/", EmailWelcomeView.as_view(), name=AccountReverseNames.email_welcome),
        path(
            "email/slack-invitation/<first_name>/",
            EmailSlackInvitationView.as_view(),
            name=AccountReverseNames.email_slack_invitation,
        ),
    ]
    logger.debug("added the email preview URL patterns to Account app URLs.")
