"""
Registers the orchestrator app with Django, and its broker with Smarter.

The app is enabled by the ``app_orchestrator_enable`` setting. While it is off, its kind and its pages aren't available.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class OrchestratorConfig(SmarterAppConfig):
    """Django app configuration of the Orchestrator app.

    See :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.backoffice.{namespace}"
    sam_brokers = {
        SAMKinds.ORCHESTRATOR.value: "smarter.apps.backoffice.orchestrator.manifest.brokers.orchestrator.SAMOrchestratorBroker",
    }
    """The brokers of the app's SAM kinds: see :mod:`smarter.apps.core.platform.sam.registry`."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    enabled_setting = "app_orchestrator_enable"
