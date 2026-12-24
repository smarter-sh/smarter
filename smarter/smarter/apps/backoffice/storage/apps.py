"""Django Config for the storage app."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class StorageConfig(SmarterAppConfig):
    """Django app configuration of the storage app.

    See :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.backoffice.{namespace}"
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    # the app has no signal receivers.
    ready_modules = ()
