"""
The web console's Account page: the single-page console's (ADR-035).

The console renders it at ``/account/``. It opens the account that the signed-in staff user or superuser is in, whose
details they can change, and finds the others that they administer. Its Add New Account button goes on to
``/account/add/`` (:mod:`smarter.apps.account.views.add_accounts`). The page's api,
:mod:`smarter.apps.account.api.web.account_editor`, decides who may change what.
"""

from smarter.apps.dashboard.views.console_app import ConsoleAppView


class EditAccountView(ConsoleAppView):
    """The Account page, ``/account/``: the single-page console's."""
