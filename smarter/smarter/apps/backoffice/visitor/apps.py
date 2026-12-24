"""Django app configuration of the Visitor app."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class VisitorConfig(SmarterAppConfig):
    """Django app configuration of the Visitor app.

    See :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`. It has no signal receivers, so :meth:`ready` imports
    nothing.
    """

    name = f"smarter.apps.backoffice.{namespace}"
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    ready_modules = ()
