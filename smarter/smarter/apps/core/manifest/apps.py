"""
Django configuration: how Django loads the Manifest app.

The app contains base classes only. It has no models, URLs or signal receivers.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class ManifestConfig(SmarterAppConfig):
    """
    The configuration of the Manifest app, the SAM engine.

    ``ready_modules`` is empty, because the app connects no signal receivers. The brokers that inherit the engine's base
    class are registered by the apps that own them, not here. See
    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.core.{namespace}"
    ready_modules = ()
    """The app connects no signal receivers."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
