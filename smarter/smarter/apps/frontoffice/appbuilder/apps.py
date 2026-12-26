"""Django Config for the App Builder app."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class AppBuilderConfig(SmarterAppConfig):
    """Django app configuration of the App Builder app.

    It has no SAM kind of its own, so ``app_appbuilder_enable`` is read where its urls are mounted. See
    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.frontoffice.{namespace}"
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    ready_modules = ("receivers", "live.receivers")
