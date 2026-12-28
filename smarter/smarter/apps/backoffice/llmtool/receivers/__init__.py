"""
Django signal receivers for the llmtool app.

Each module holds the receivers of one kind of work, alongside its signals in
:mod:`smarter.apps.backoffice.llmtool.signals`. Importing this package, as
:meth:`smarter.apps.backoffice.llmtool.apps.PluginConfig.ready` does, connects them all.

- :mod:`.plugin`: the lifecycle of every plugin.
- :mod:`.models`: the llmtool Django models' post_save and pre_delete signals.
- :mod:`.websearch`: WebsearchPlugin searches and page reads.
- :mod:`.extension`: Smarter Extensions.
- :mod:`~smarter.apps.backoffice.llmtool.receivers.approvals`: tool calls that wait for an approver.
- :mod:`.sql`, :mod:`.api`, :mod:`.image_search`, :mod:`~smarter.apps.backoffice.llmtool.receivers.file_library` and
  :mod:`.skill`: the request lifecycle of each plugin kind's tool calls.
"""

from smarter_types import SAMKinds

from smarter.lib.django.listview_cache import connect_listview_cache

from . import (  # noqa: F401
    api,
    approvals,
    extension,
    file_library,
    image_search,
    models,
    plugin,
    skill,
    sql,
    websearch,
)
from .utils import response_characters

# the list view's cached pages are stale when the resources that it shows change. See smarter.apps.core.account.api.web.listview.
connect_listview_cache(
    "Plugin",
    "llmtool.PluginMeta",
    "llmtool.PluginDataBase",
    "llmtool.PluginPrompt",
    "llmtool.PluginSelector",
    "llmclient.LLMClientPlugin",
)
# the Secret list shows whether a Secret is in use, which depends on this app's resources.
connect_listview_cache(SAMKinds.SECRET.value, "llmtool.PluginDataWebsearch")

__all__ = [
    "api",
    "approvals",
    "extension",
    "file_library",
    "image_search",
    "models",
    "plugin",
    "response_characters",
    "skill",
    "sql",
    "websearch",
]
