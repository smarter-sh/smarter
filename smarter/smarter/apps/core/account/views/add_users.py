"""
The web console's Add New User page: the single-page console's (ADR-035).

The console renders it at ``/account/users/add/``. A staff user or a superuser adds users to an account there, one at a
time, or a whole class from a CSV file or a spreadsheet's cells. The page's api,
:mod:`smarter.apps.core.account.api.web.new_users`, decides who may add whom, and adds each with ``manage.py create_user``.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class AddUsersView(ConsoleAppView):
    """The Add New User page, ``/account/users/add/``: the single-page console's."""
