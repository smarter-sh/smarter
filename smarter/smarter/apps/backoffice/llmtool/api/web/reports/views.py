"""
The views of the usage reports of an LLM tool (a plugin) or an Extension, in the web console's api.

Each is a :mod:`smarter.apps.core.account.reports.engine.views` view, with its kind of resource: see that module for their query strings and answers.
"""

from smarter.apps.backoffice.llmtool.reports.usage import (
    EXTENSION_REPORTS,
    PLUGIN_REPORTS,
)
from smarter.apps.core.account.reports.engine.views import (
    ResourceHistoryViewBase,
    ResourceSummaryViewBase,
    ResourceUsageViewBase,
)


class PluginSummaryView(ResourceSummaryViewBase):
    """The usage of every one of the plugins that the user may read."""

    report_kind = PLUGIN_REPORTS
    url_kwarg = "plugin_id"


class PluginUsageView(ResourceUsageViewBase):
    """The usage report of a plugin."""

    report_kind = PLUGIN_REPORTS
    url_kwarg = "plugin_id"


class PluginHistoryView(ResourceHistoryViewBase):
    """A page of the history of a plugin: its requests, newest first."""

    report_kind = PLUGIN_REPORTS
    url_kwarg = "plugin_id"


class ExtensionSummaryView(ResourceSummaryViewBase):
    """The usage of every one of the Extensions that the user may read."""

    report_kind = EXTENSION_REPORTS
    url_kwarg = "slug"


class ExtensionUsageView(ResourceUsageViewBase):
    """The usage report of an Extension."""

    report_kind = EXTENSION_REPORTS
    url_kwarg = "slug"


class ExtensionHistoryView(ResourceHistoryViewBase):
    """A page of the history of an Extension: its requests, newest first."""

    report_kind = EXTENSION_REPORTS
    url_kwarg = "slug"


__all__ = [
    "ExtensionHistoryView",
    "ExtensionSummaryView",
    "ExtensionUsageView",
    "PluginHistoryView",
    "PluginSummaryView",
    "PluginUsageView",
]
