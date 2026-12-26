"""
The web console's Add New User page, ``/account/users/add/``.

An administrator adds users to an account here: one at a time, or a whole class from a CSV file or from cells copied out
of a spreadsheet.

The single-page console renders the page (ADR-035), so this module contains only the view that serves its path. The
page's api, :mod:`smarter.apps.core.account.api.web.new_users`, decides who may add whom, and adds each user with
``manage.py create_user``.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class AddUsersView(ConsoleAppView):
    """
    Serves the Add New User page of the web console, at ``/account/users/add/``.

    The response is the single-page console's ``index.html``, which
    :class:`~smarter.apps.core.platform.console.app.ConsoleAppView` returns for every console path. The browser then
    renders the page and calls the api. The view itself checks no permission, because the api does.

    The subclass exists to give the url its name, ``account:add_users_view``.
    """
