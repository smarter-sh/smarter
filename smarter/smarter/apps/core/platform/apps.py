"""Django app configuration of the platform app."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from smarter.common.conf import smarter_settings

from .app_config import SmarterAppConfig
from .const import namespace, presentation_app_name


class PlatformConfig(SmarterAppConfig):
    """Django app configuration of the platform app.

    See :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.core.{namespace}"
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    ready_modules = ("checks", "sam.checks", "receivers", "signals")
