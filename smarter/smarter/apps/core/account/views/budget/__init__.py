"""
The Budget pages of the web console, where people see their spending limits and how much of them is left.

A budget is a spending limit, such as $10 per month, that can be attached to any number of users, LLMClients and other
resources. Superusers see every budget here, and other users those that apply to something whose budgets they may see.

- :mod:`~smarter.apps.core.account.views.budget.listview`: the list, and the API from which it gets the budgets.
- :mod:`~smarter.apps.core.account.views.budget.detailview`: the page that shows the manifest of one budget.
- :mod:`~smarter.apps.core.account.views.budget.urls`: their URLs, under ``/budget/``.
- :mod:`~smarter.apps.core.account.views.budget.const`: the URL namespace.

A budget is created with a manifest, by :mod:`smarter.apps.core.identity.manifest.brokers.budget`.
:mod:`smarter.apps.core.account.models.budget` enforces it.
"""
