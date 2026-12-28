"""
The Django configuration of the visitor app, which Django loads because ``INSTALLED_APPS`` lists the app.

:class:`VisitorConfig` declares only the app's name and its title in the Django admin. The visitor app has no SAM kind,
no services for the core apps and no feature flag: an LLMClient's own manifest turns profiles and memories on, with
``spec.config.profile`` and ``spec.config.memory``. See :mod:`smarter.apps.core.platform.app_config` for what an app
configuration can declare, and for what happens when the platform starts.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class VisitorConfig(SmarterAppConfig):
    """
    Django's configuration of the visitor app.

    - ``name``: the app's module. Its last part, ``visitor``, is also the app's label, with which its tables' names
      begin.
    - ``verbose_name``: the app's title in the Django admin, the platform's brand and then "Visitor", translated when it
      is shown.
    - ``ready_modules``: empty, since the app has no signal receivers to import at startup.

    See :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig` for the behavior that it inherits.
    """

    name = f"smarter.apps.backoffice.{namespace}"
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    ready_modules = ()
