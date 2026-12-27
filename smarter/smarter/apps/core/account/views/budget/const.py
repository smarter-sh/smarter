"""
The name under which the URLs of the web console's Budget pages are registered.

A budget is a spending limit, such as $10 per month for each student, and the Budget pages show how much of it has been
used. Other parts of the web console link to them, among them the sidebar and the dashboard's quick actions.

``namespace`` is the prefix that distinguishes the names of these URLs from those of other apps, as in
``budget:budget_list_view``. :mod:`smarter.urls.console` mounts the pages with it, and
:class:`smarter.apps.core.account.views.budget.urls.BudgetReverseNames` offers it to the code that links to them. The
Budget pages belong to the Account app, but have a namespace of their own, because their URLs begin with ``/budget/``,
not ``/account/``.
"""

namespace = "budget"
