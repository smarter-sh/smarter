"""
Django configuration: how Django loads the Platform app.

The app is the foundation that the other apps are built on. It has no feature flag, because the platform doesn't work
without it, and no database tables of its own.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from smarter.common.conf import smarter_settings

from .app_config import SmarterAppConfig
from .const import namespace, presentation_app_name


class PlatformConfig(SmarterAppConfig):
    """
    Registers the Platform app with Django, and starts the checks and the log entries that cover the whole platform.

    Django creates one instance when a process starts, and calls its ``ready()``, which
    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig` implements.

    **Fields**

    - ``name``: the app's module.
    - ``verbose_name``: the platform's brand and the word Platform, in the reader's language.
    - ``ready_modules``: the modules to import. :mod:`~smarter.apps.core.platform.checks` and
      :mod:`~smarter.apps.core.platform.sam.checks` add their checks to ``manage.py check``, and
      :mod:`~smarter.apps.core.platform.receivers` connects the receivers that log API requests and the use of API keys.
    """

    name = f"smarter.apps.core.{namespace}"
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    ready_modules = ("checks", "sam.checks", "receivers", "signals")
