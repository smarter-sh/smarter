"""
The page that shows one budget's manifest in the web console, at ``/budget/budgets/<hashed id>/``.

A budget is a spending limit, such as $10 per month for each student. The list of budgets shows how much has been spent.
This page shows how the budget is defined: its limits, its period, what happens when a limit is reached, and to which
resources it is attached. All of that is in its manifest, the YAML document from which it was created.

**How it works**

1. A user chooses a budget in the list, and the browser opens the page's URL.
2. :class:`BudgetDetailView` returns the web console's ``index.html``, as it would for any budget, and for one that
   doesn't exist. The console is a single-page app (ADR-035).
3. The console requests the manifest from the dashboard's resource API,
   :mod:`smarter.apps.backoffice.console.resource_detail`, and displays it.

**Security**

The page itself contains no data, so the view checks no permission. The API does: it returns a budget only if
``Budget.is_readable_by()`` allows it for the user.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class BudgetDetailView(ConsoleAppView):
    """
    Serves the manifest page of a Budget, at ``/budget/budgets/<hashed id>/``.

    The response is the single-page console's ``index.html``, which
    :class:`~smarter.apps.core.platform.console.app.ConsoleAppView` returns for every console path. The browser then
    renders the page and requests the manifest. The view itself checks no permission, because the api does.

    The subclass exists to give the url its name, which
    :func:`smarter.apps.backoffice.console.console_pages.console_paths` reverses.
    """
