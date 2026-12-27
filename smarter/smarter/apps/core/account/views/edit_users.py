"""
The web console's Users page, ``/account/users/``.

An administrator views and changes the details of users here. The page opens the user record of the signed-in staff user
or superuser, and can find the other users of the accounts that they administer. Its Add New User button leads to
``/account/users/add/`` (:mod:`smarter.apps.core.account.views.add_users`).

The single-page console renders the page (ADR-035), so this module contains only the view that serves its path. The
page's api, :mod:`smarter.apps.core.account.api.web.user_editor`, decides who may change whom.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class EditUsersView(ConsoleAppView):
    """
    Serves the Users page of the web console, at ``/account/users/``.

    The response is the single-page console's ``index.html``, which
    :class:`~smarter.apps.core.platform.console.app.ConsoleAppView` returns for every console path. The browser then
    renders the page and calls the api. The view itself checks no permission, because the api does.

    The subclass exists to give the url its name, ``account:edit_users_view``.
    """
