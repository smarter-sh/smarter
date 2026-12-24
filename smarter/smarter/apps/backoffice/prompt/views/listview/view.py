"""
The LLMClient list page, ``/workbench/``, which the single-page console serves (ADR-035).

The console renders ``@smarter/llmclient-list``'s list at the page's path, and the list calls its list api,
:mod:`smarter.apps.backoffice.prompt.views.listview.api`. The page keeps its view class, named after the list api's, which
:func:`smarter.apps.core.account.api.web.listview.registry.listview_registry` pairs it with, so that the dashboard's global search links to it.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class PromptListView(ConsoleAppView):
    """The LLMClient list page: the single-page console's, at the path that Django served it at."""
