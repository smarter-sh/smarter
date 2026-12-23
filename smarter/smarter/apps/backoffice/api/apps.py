"""Django app configuration of the API app."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.apps.core.platform.services import CONSOLE_SESSION
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class ApiConfig(SmarterAppConfig):
    """Django app configuration of the API app.

    See :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.backoffice.{namespace}"
    services = {
        CONSOLE_SESSION: "smarter.apps.backoffice.console.session.views.console_session",
    }
    """The functions that the API app provides to the core apps: see :mod:`smarter.apps.core.platform.services`."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    ready_modules = ("smarter.lib.django.checks", "receivers")
