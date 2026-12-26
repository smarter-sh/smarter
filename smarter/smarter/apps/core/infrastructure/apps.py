"""
Django configuration: how Django loads the infrastructure app.

Django reads :class:`InfrastructureConfig` when a process starts, and calls its ``ready()`` method after it has loaded
the models of every app. ``ready()`` imports the app's receivers, without which the services would send their signals,
but nothing would log them or write the ledger.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class InfrastructureConfig(SmarterAppConfig):
    """
    The configuration of the infrastructure app.

    It declares only the app's name and its label in the Django admin. The base class,
    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`, provides ``ready()``, which imports the default
    ``ready_modules``: ``receivers`` and ``signals``. The app has no SAM kind and no feature flag, so it is always
    enabled.
    """

    name = f"smarter.apps.core.{namespace}"
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
