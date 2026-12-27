"""
The Django models of the llmtool app: plugins, Smarter Extensions, and requests for approval of tool calls.

A plugin is several rows:

- :class:`PluginMeta`: its name, owner and class;
- :class:`PluginSelector`: when its tool is offered to the LLM, and :class:`PluginSelectorHistory`, each time that it
  was;
- :class:`PluginPrompt`: its prompt settings;
- one :class:`PluginDataBase` subclass, by its class: :class:`PluginDataStatic`, :class:`PluginDataSql`,
  :class:`PluginDataApi`, :class:`PluginDataSkill`, :class:`PluginDataWebsearch`, :class:`PluginDataImageSearch` or
  :class:`PluginDataFileLibrary`.

An installed extension is an :class:`Extension`, with its versions, settings and resources. A tool call that waits for a
person is a :class:`ToolCallApproval`.
"""

from smarter.apps.core.platform.sam.kinds import SAMKinds

from .exceptions import PluginDataValueError
from .extension import (
    Extension,
    ExtensionResource,
    ExtensionSetting,
    ExtensionSource,
    ExtensionTrustBadge,
    ExtensionVersion,
)
from .plugin_data_api import PluginDataApi
from .plugin_data_base import PluginDataBase
from .plugin_data_file_library import PluginDataFileLibrary
from .plugin_data_image_search import PluginDataImageSearch
from .plugin_data_skill import PluginDataSkill
from .plugin_data_sql import PluginDataSql
from .plugin_data_static import PluginDataStatic
from .plugin_data_websearch import PluginDataWebsearch
from .plugin_meta import PluginMeta
from .plugin_prompt import PluginPrompt
from .plugin_selector import PluginSelector
from .plugin_selector_history import (
    PluginSelectorHistory,
    PluginSelectorHistorySerializer,
)
from .tool_call_approval import ToolCallApproval
from .validators import validate_openai_parameters_dict

PluginDataType = (
    type[PluginDataStatic]
    | type[PluginDataApi]
    | type[PluginDataSql]
    | type[PluginDataSkill]
    | type[PluginDataWebsearch]
    | type[PluginDataImageSearch]
    | type[PluginDataFileLibrary]
)
PLUGIN_DATA_MAP: dict[str, PluginDataType] = {
    SAMKinds.API_PLUGIN.value: PluginDataApi,
    SAMKinds.SQL_PLUGIN.value: PluginDataSql,
    SAMKinds.STATIC_PLUGIN_V2.value: PluginDataStatic,
    SAMKinds.STATIC_PLUGIN.value: PluginDataStatic,
    SAMKinds.SKILL_PLUGIN.value: PluginDataSkill,
    SAMKinds.WEBSEARCH_PLUGIN.value: PluginDataWebsearch,
    SAMKinds.IMAGE_SEARCH_PLUGIN.value: PluginDataImageSearch,
    SAMKinds.FILE_LIBRARY_PLUGIN.value: PluginDataFileLibrary,
}
"""The model of each kind of plugin's data."""


__all__ = [
    "Extension",
    "ExtensionResource",
    "ExtensionSetting",
    "ExtensionSource",
    "ExtensionTrustBadge",
    "ExtensionVersion",
    "PluginDataBase",
    "PluginDataStatic",
    "PluginDataApi",
    "PluginDataSkill",
    "PluginDataSql",
    "PluginDataWebsearch",
    "PluginDataImageSearch",
    "PluginDataFileLibrary",
    "PluginMeta",
    "PluginPrompt",
    "PluginSelector",
    "PluginSelectorHistory",
    "PluginSelectorHistorySerializer",
    "PluginDataValueError",
    "ToolCallApproval",
    "PLUGIN_DATA_MAP",
    "validate_openai_parameters_dict",
]
