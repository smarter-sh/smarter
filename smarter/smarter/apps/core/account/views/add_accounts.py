"""
The web console's Add New Account page, ``/account/add/``.

An administrator creates accounts here, such as one for each section of a course. They can add one at a time, or several
from a CSV file or from cells copied out of a spreadsheet, and then add the users on the Add New User page
(:mod:`smarter.apps.core.account.views.add_users`).

The single-page console renders the page (ADR-035), so this module contains only the view that serves its path. The
page's api, :mod:`smarter.apps.core.account.api.web.new_accounts`, admits staff and superusers, and creates each account
with ``manage.py create_account``.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class AddAccountsView(ConsoleAppView):
    """
    Serves the Add New Account page of the web console, at ``/account/add/``.

    The response is the single-page console's ``index.html``, which
    :class:`~smarter.apps.core.platform.console.app.ConsoleAppView` returns for every console path. The browser then
    renders the page and calls the api. The view itself checks no permission, because the api does.

    The subclass exists to give the url its name, ``account:add_accounts_view``.
    """
