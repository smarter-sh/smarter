"""
The URLs of the web console's Budget pages, where people see their spending limits and what remains of them.

- ``/budget/``: the list of budgets, with what each person or resource has spent.
- ``/budget/budgets/<hashed_id>/``: the manifest of one budget, which defines its limits.

The hashed id is a short text that stands for the budget's primary key, so that the key isn't visible in the URL.

:mod:`smarter.urls.console` mounts these URLs at ``/budget/``. They serve pages only. The API from which the list gets
its data, and with which it deletes a budget, has its URLs in :mod:`smarter.apps.core.account.api.web.urls`.

To link to a page, look up its URL by a name in :class:`BudgetReverseNames`:

.. code-block:: python

    reverse(BudgetReverseNames.namespace, BudgetReverseNames.listview)  # "/budget/"
"""

from django.urls import path

from smarter.common.utils import to_snake_case

from .const import namespace
from .detailview import BudgetDetailView
from .listview import BudgetListView

app_name = namespace


class BudgetReverseNames:
    """
    The names of the urls of the web console's Budget pages.

    Code that needs the url of a page passes one of these names, with ``namespace``, to
    :func:`~smarter.lib.django.shortcuts.reverse`, instead of writing the path. Each name is the snake_case form of the
    view's class name, e.g. ``budget_list_view``.

    The endpoints that the list page calls belong to the web console's api: see
    :class:`smarter.apps.core.account.api.web.urls.AccountApiWebReverseNames`.
    """

    namespace = namespace

    detailview = to_snake_case(BudgetDetailView.__name__)
    listview = to_snake_case(BudgetListView.__name__)


urlpatterns = [
    path("", BudgetListView.as_view(), name=BudgetReverseNames.listview),
    path("budgets/<str:hashed_id>/", BudgetDetailView.as_view(), name=BudgetReverseNames.detailview),
]
