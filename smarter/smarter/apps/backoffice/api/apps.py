"""Django app configuration of the API app."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from smarter.apps.core.platform.services import CONSOLE_SESSION
from smarter.common.conf import smarter_settings
from smarter.lib.django.apps import SmarterAppConfig

from .const import namespace, presentation_app_name


class ApiConfig(SmarterAppConfig):
    """Django app configuration of the API app.

    See :class:`~smarter.lib.django.apps.SmarterAppConfig`.
    """

    name = f"smarter.apps.backoffice.{namespace}"
    services = {
        CONSOLE_SESSION: "smarter.apps.backoffice.api.web.session.views.console_session",
    }
    """The functions that the API app provides to the core apps: see :mod:`smarter.apps.core.platform.services`."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    ready_modules = ("smarter.lib.django.checks", "receivers")
