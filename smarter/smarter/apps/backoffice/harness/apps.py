"""
The Django app configuration of the Harness app, ``smarter.apps.backoffice.harness``.

The app runs every prompt. It has no SAM kind and no models, and it has no feature flag: Smarter can't answer a prompt
without it.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class HarnessConfig(SmarterAppConfig):
    """
    Django's configuration of the Harness app.

    - ``name``: the app's module. Its last part, ``harness``, is also the app's label.
    - ``verbose_name``: the app's title, the platform's brand and then "Harness", translated when it is shown.
    - ``ready_modules``: the app's signal receivers, which write each step of a prompt to the log, and its signals.
      Django imports them at startup, which connects the receivers.

    See :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig` for the behavior that it inherits.
    """

    name = f"smarter.apps.backoffice.{namespace}"
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    ready_modules = ("receivers", "signals")
