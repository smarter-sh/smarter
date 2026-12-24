"""
The web console's Add New Account page: the single-page console's (ADR-035).

The console renders it at ``/account/add/``. A staff user or a superuser creates accounts there, one at a time, or
several from a CSV file or a spreadsheet's cells, and then adds their users on the Add New User page
(:mod:`smarter.apps.core.account.views.add_users`). The page's api, :mod:`smarter.apps.core.account.api.web.new_accounts`,
creates each with ``manage.py create_account``.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class AddAccountsView(ConsoleAppView):
    """The Add New Account page, ``/account/add/``: the single-page console's."""
