"""
The Django app configuration of the llmtool app.

The app has the resources that an LLM calls as tools: every kind of plugin, and Smarter Extensions.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import TASK_NAME_PREFIX, namespace, presentation_app_name


class PluginConfig(SmarterAppConfig):
    """
    The Django app configuration of the llmtool app.

    It registers the app's SAM kinds with their brokers, the resources that an LLM calls as tools, and the task that the
    tool worker runs. ``SMARTER_APP_LLMTOOL_ENABLE`` says whether the web console serves the app's pages. See
    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.backoffice.{namespace}"
    sam_brokers = {
        SAMKinds.API_PLUGIN.value: "smarter.apps.backoffice.llmtool.manifest.brokers.api_plugin.SAMApiPluginBroker",
        SAMKinds.FILE_LIBRARY_PLUGIN.value: "smarter.apps.backoffice.llmtool.manifest.brokers.file_library_plugin.SAMFileLibraryPluginBroker",
        SAMKinds.IMAGE_SEARCH_PLUGIN.value: "smarter.apps.backoffice.llmtool.manifest.brokers.image_search_plugin.SAMImageSearchPluginBroker",
        SAMKinds.SKILL_PLUGIN.value: "smarter.apps.backoffice.llmtool.manifest.brokers.skill_plugin.SAMSkillPluginBroker",
        SAMKinds.SQL_PLUGIN.value: "smarter.apps.backoffice.llmtool.manifest.brokers.sql_plugin.SAMSqlPluginBroker",
        SAMKinds.STATIC_PLUGIN_V2.value: "smarter.apps.backoffice.llmtool.manifest.brokers.static_plugin.SAMStaticPluginBroker",
        SAMKinds.STATIC_PLUGIN.value: "smarter.apps.backoffice.llmtool.manifest.brokers.plugin.SAMPluginBroker",
        SAMKinds.WEBSEARCH_PLUGIN.value: "smarter.apps.backoffice.llmtool.manifest.brokers.websearch_plugin.SAMWebsearchPluginBroker",
    }
    """The brokers of the app's SAM kinds: see :mod:`smarter.apps.core.platform.sam.registry`."""
    tool_locator_prefixes = ("pluginmeta", "extension")
    """The app's resources that an LLM calls as a tool."""
    tool_worker_tasks = (f"{TASK_NAME_PREFIX}.run_tool_call",)
    """The app's only task that the tool worker runs."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    enabled_setting = "app_llmtool_enable"
