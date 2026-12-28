"""
The Django app configuration of the API app.

Django reads it when the platform starts. The API app holds the platform's api, under ``/api/``: the versioned public
api, ``/api/v1/``, and the web console's own api, ``/api/web/``.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.apps.core.platform.services import CONSOLE_SESSION
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class ApiConfig(SmarterAppConfig):
    """
    Register the API app with Django, and give the core apps the console's session function.

    ``ready_modules`` is imported when the app is ready: it registers Smarter's own system checks. See
    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.backoffice.{namespace}"
    services = {
        CONSOLE_SESSION: "smarter.apps.backoffice.console.session.views.console_session",
    }
    """The functions that the API app provides to the core apps: see :mod:`smarter.apps.core.platform.services`."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    ready_modules = ("smarter.lib.django.checks",)
