"""The Django app configuration of the llmclient app."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class LLMClientConfig(SmarterAppConfig):
    """
    The configuration of the llmclient app, which serves LLMClients and their chat APIs.

    ``SMARTER_APP_LLMCLIENT_ENABLE=false`` disables the app. ``cors`` is among the modules that it imports at startup,
    because it contains a signal receiver.
    """

    name = f"smarter.apps.frontoffice.{namespace}"
    sam_brokers = {
        SAMKinds.LLM_CLIENT.value: "smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient.SAMLLMClientBroker",
    }
    """The dotted path of the broker of each SAM kind of the app.

    See :mod:`smarter.apps.core.platform.sam.registry`.
    """
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    enabled_setting = "app_llmclient_enable"
    ready_modules = ("cors", "receivers", "signals")
