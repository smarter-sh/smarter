"""Django app configuration of smarter.apps.core.drf, which holds API keys and token authentication."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.apps.core.platform.services import ISSUE_STUDENT_API_KEY
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class DrfConfig(SmarterAppConfig):
    """Django app configuration of the API Keys app.

    See :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.core.{namespace}"
    sam_brokers = {
        SAMKinds.AUTH_TOKEN.value: "smarter.apps.core.drf.manifest.brokers.auth_token.SAMSmarterAuthTokenBroker",
    }
    """The brokers of the app's SAM kinds: see :mod:`smarter.apps.core.platform.sam.registry`."""
    services = {
        ISSUE_STUDENT_API_KEY: "smarter.apps.core.drf.student_keys.issue_student_api_key",
    }
    """The functions that the app provides to the core apps: see :mod:`smarter.apps.core.platform.services`."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    ready_modules = ("receivers",)
    """Its receivers keep the cached API keys current.

    Token authentication's signals are logged by :mod:`smarter.apps.core.platform.receivers`.
    """
