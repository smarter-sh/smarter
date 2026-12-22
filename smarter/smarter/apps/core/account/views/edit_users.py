"""
The web console's Users page: the single-page console's (ADR-035).

The console renders it at ``/account/users/``. It opens the signed-in staff user's or superuser's own user, whose
details they can change, and finds the other users of the accounts that they administer. Its Add New User button goes on
to ``/account/users/add/`` (:mod:`smarter.apps.core.account.views.add_users`). The page's api,
:mod:`smarter.apps.core.account.api.web.user_editor`, decides who may change whom.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class EditUsersView(ConsoleAppView):
    """The Users page, ``/account/users/``: the single-page console's."""
