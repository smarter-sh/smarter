"""Django Config for the LLMHost app."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.common.conf import smarter_settings
from smarter.lib.django.apps import SmarterAppConfig

from .const import namespace, presentation_app_name


class LLMHostConfig(SmarterAppConfig):
    """Django app configuration of the LLMHost app.

    See :class:`~smarter.lib.django.apps.SmarterAppConfig`.
    """

    name = f"smarter.apps.backoffice.{namespace}"
    sam_brokers = {
        SAMKinds.LLM_HOST.value: "smarter.apps.backoffice.llmhost.manifest.brokers.llmhost.SAMLLMHostBroker",
        SAMKinds.LLM_HOST_COMPUTE.value: "smarter.apps.backoffice.llmhost.manifest.brokers.llmhost_compute.SAMLLMHostComputeBroker",
    }
    """The brokers of the app's SAM kinds: see :mod:`smarter.apps.core.platform.sam.registry`."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    enabled_setting = "app_llmhost_enable"
