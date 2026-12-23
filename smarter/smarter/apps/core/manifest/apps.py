"""This module is used to configure the Smarter manifest app."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class ManifestConfig(SmarterAppConfig):
    """Django app configuration of the Manifest app, the SAM engine.

    See :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.core.{namespace}"
    ready_modules = ()
    """The app connects no signal receivers."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
