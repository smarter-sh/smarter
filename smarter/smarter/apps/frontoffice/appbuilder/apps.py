"""
Django configuration: how Django loads the App Builder app.

Django reads :class:`AppBuilderConfig` when a process starts, and calls its ``ready()`` method after it has loaded the
models of every app.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class AppBuilderConfig(SmarterAppConfig):
    """
    The configuration of the App Builder app.

    ``ready_modules`` lists the two modules that connect signal receivers when Django starts:
    :mod:`~smarter.apps.frontoffice.appbuilder.receivers`, which logs App Builder's activity, and
    :mod:`~smarter.apps.frontoffice.appbuilder.live.receivers`, which sends events to the browser.

    App Builder has no SAM kind of its own that an operator could disable. The setting ``app_appbuilder_enable`` turns
    App Builder on and off, and is read where the app's URLs are mounted. See
    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.frontoffice.{namespace}"
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    ready_modules = ("receivers", "live.receivers")
