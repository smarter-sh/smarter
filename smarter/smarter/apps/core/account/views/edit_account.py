"""
The web console's Account page, ``/account/``.

An administrator views and changes the details of an account here, such as its name, address and time zone. The page
opens the account in which the signed-in staff user or superuser is working, and can find the other accounts that they
administer. Its Add New Account button leads to ``/account/add/`` (:mod:`smarter.apps.core.account.views.add_accounts`).

The single-page console renders the page (ADR-035), so this module contains only the view that serves its path. The
page's api, :mod:`smarter.apps.core.account.api.web.account_editor`, decides who may change what.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class EditAccountView(ConsoleAppView):
    """
    Serves the Account page of the web console, at ``/account/``.

    The response is the single-page console's ``index.html``, which
    :class:`~smarter.apps.core.platform.console.app.ConsoleAppView` returns for every console path. The browser then
    renders the page and calls the api. The view itself checks no permission, because the api does.

    The subclass exists to give the url its name, ``account:edit_account_view``.
    """
