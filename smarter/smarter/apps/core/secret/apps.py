"""Secret app configuration."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.apps.core.platform.services import RESOLVE_SECRET
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class SecretConfig(SmarterAppConfig):
    """Django app configuration of the Secret app.

    See :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.core.{namespace}"
    sam_brokers = {
        SAMKinds.SECRET.value: "smarter.apps.core.secret.manifest.brokers.secret.SAMSecretBroker",
    }
    """The brokers of the app's SAM kinds: see :mod:`smarter.apps.core.platform.sam.registry`."""
    services = {
        RESOLVE_SECRET: "smarter.apps.core.secret.utils.resolve_secret",
    }
    """The functions that the app provides to the core apps: see :mod:`smarter.apps.core.platform.services`."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    enabled_setting = "app_secret_enable"
