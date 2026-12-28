"""The Django app configuration of the Proxy app: its name, the broker of its kind, and the setting that enables it."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class ProxyConfig(SmarterAppConfig):
    """
    The Django app configuration of the Proxy app.

    The app's urls are mounted only while ``smarter_settings.app_proxy_enable`` is set. See
    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.backoffice.{namespace}"
    """The app's dotted path."""

    sam_brokers = {
        SAMKinds.PROXY.value: "smarter.apps.backoffice.proxy.manifest.brokers.proxy.SAMProxyBroker",
    }
    """The brokers of the app's SAM kinds.

    See :mod:`smarter.apps.core.platform.sam.registry`.
    """
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    """The app's name in the Django admin."""

    enabled_setting = "app_proxy_enable"
    """The setting that enables the app."""
