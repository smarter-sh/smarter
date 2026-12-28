"""
The Django app configuration of the mcpclient app.

It registers the broker of the MCPClient kind, and tells the usage reports that an LLM calls an MCPClient as a tool.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class MCPClientConfig(SmarterAppConfig):
    """
    The Django app configuration of the mcpclient app.

    ``APP_MCPCLIENT_ENABLE`` turns the app on or off. See
    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig` for what each attribute does.
    """

    name = f"smarter.apps.backoffice.{namespace}"
    sam_brokers = {
        SAMKinds.MCP_CLIENT.value: "smarter.apps.backoffice.mcpclient.manifest.brokers.mcpclient.SAMMCPClientBroker",
    }
    """The brokers of the app's SAM kinds: see :mod:`smarter.apps.core.platform.sam.registry`."""
    tool_locator_prefixes = ("mcpclient",)
    """The app's resources that an LLM calls as a tool."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    enabled_setting = "app_mcpclient_enable"
