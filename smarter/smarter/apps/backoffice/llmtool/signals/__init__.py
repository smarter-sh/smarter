"""
Signals for the llmtool app.

Each module holds the signals of one kind of work, and this package re-exports them all, so
that ``from smarter.apps.backoffice.llmtool.signals import plugin_called`` works for every signal.

- :mod:`.plugin`: the lifecycle of every plugin: create, clone, update, delete, select and call.
- :mod:`.websearch`: WebsearchPlugin searches and page reads.
- :mod:`.extension`: Smarter Extensions: installation, and calls to their tools.
- :mod:`.approvals`: tool calls that wait for an approver: the request, and how it was decided.
- :mod:`.sql`, :mod:`.api`, :mod:`.image_search`, :mod:`~smarter.apps.backoffice.llmtool.signals.file_library` and
  :mod:`.skill`: the request lifecycle signals of each plugin kind's tool calls. See
  :mod:`smarter.apps.backoffice.llmtool.plugin.request`.
"""

from .api import (
    api_plugin_authenticated,
    api_plugin_authentication_failed,
    api_plugin_failed,
    api_plugin_request_completed,
    api_plugin_request_started,
    api_plugin_responded,
)
from .approvals import (
    tool_call_approval_approved,
    tool_call_approval_denied,
    tool_call_approval_expired,
    tool_call_approval_failed,
    tool_call_approval_requested,
)
from .extension import (
    extension_disabled,
    extension_enabled,
    extension_installed,
    extension_tool_called,
    extension_tool_completed,
    extension_tool_failed,
    extension_tool_responded,
    extension_uninstalled,
    extension_upgraded,
)
from .file_library import (
    file_library_plugin_authenticated,
    file_library_plugin_authentication_failed,
    file_library_plugin_failed,
    file_library_plugin_request_completed,
    file_library_plugin_request_started,
    file_library_plugin_responded,
)
from .image_search import (
    image_search_plugin_authenticated,
    image_search_plugin_authentication_failed,
    image_search_plugin_failed,
    image_search_plugin_request_completed,
    image_search_plugin_request_started,
    image_search_plugin_responded,
)
from .plugin import (
    broker_ready,
    plugin_called,
    plugin_cloned,
    plugin_created,
    plugin_deleted,
    plugin_deleting,
    plugin_ready,
    plugin_responded,
    plugin_selected,
    plugin_updated,
    search_term_matched,
)
from .skill import (
    skill_plugin_failed,
    skill_plugin_request_completed,
    skill_plugin_request_started,
    skill_plugin_responded,
    skill_plugin_retrieval_failed,
    skill_plugin_retrieval_started,
    skill_plugin_retrieved,
)
from .sql import (
    sql_plugin_authenticated,
    sql_plugin_authentication_failed,
    sql_plugin_failed,
    sql_plugin_request_completed,
    sql_plugin_request_started,
    sql_plugin_responded,
)
from .websearch import (
    websearch_failed,
    websearch_fetched,
    websearch_searched,
)

__all__ = [
    "api_plugin_authenticated",
    "api_plugin_authentication_failed",
    "api_plugin_failed",
    "api_plugin_request_completed",
    "api_plugin_request_started",
    "api_plugin_responded",
    "broker_ready",
    "extension_disabled",
    "extension_enabled",
    "extension_installed",
    "extension_tool_called",
    "extension_tool_completed",
    "extension_tool_failed",
    "extension_tool_responded",
    "extension_uninstalled",
    "extension_upgraded",
    "file_library_plugin_authenticated",
    "file_library_plugin_authentication_failed",
    "file_library_plugin_failed",
    "file_library_plugin_request_completed",
    "file_library_plugin_request_started",
    "file_library_plugin_responded",
    "image_search_plugin_authenticated",
    "image_search_plugin_authentication_failed",
    "image_search_plugin_failed",
    "image_search_plugin_request_completed",
    "image_search_plugin_request_started",
    "image_search_plugin_responded",
    "plugin_called",
    "plugin_cloned",
    "plugin_created",
    "plugin_deleted",
    "plugin_deleting",
    "plugin_ready",
    "plugin_responded",
    "plugin_selected",
    "plugin_updated",
    "search_term_matched",
    "skill_plugin_failed",
    "skill_plugin_request_completed",
    "skill_plugin_request_started",
    "skill_plugin_responded",
    "skill_plugin_retrieval_failed",
    "skill_plugin_retrieval_started",
    "skill_plugin_retrieved",
    "sql_plugin_authenticated",
    "sql_plugin_authentication_failed",
    "sql_plugin_failed",
    "sql_plugin_request_completed",
    "sql_plugin_request_started",
    "sql_plugin_responded",
    "tool_call_approval_approved",
    "tool_call_approval_denied",
    "tool_call_approval_expired",
    "tool_call_approval_failed",
    "tool_call_approval_requested",
    "websearch_failed",
    "websearch_fetched",
    "websearch_searched",
]
