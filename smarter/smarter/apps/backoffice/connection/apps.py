"""
The Django app configuration of the Connection app.

:class:`ConnectionConfig` registers the app with Django, and its two brokers with the registry of SAM kinds, so that the
cli and the api can apply and describe manifests of the kinds ``ApiConnection`` and ``SqlConnection``.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class ConnectionConfig(SmarterAppConfig):
    """
    The configuration of the Connection app, which provides the kinds ApiConnection and SqlConnection.

    The platform includes the app only if ``smarter_settings.app_connection_enable`` is True. See
    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`, which implements that check and imports the app's
    signal receivers.
    """

    name = f"smarter.apps.backoffice.{namespace}"
    sam_brokers = {
        SAMKinds.API_CONNECTION.value: "smarter.apps.backoffice.connection.manifest.brokers.api_connection.SAMApiConnectionBroker",
        SAMKinds.SQL_CONNECTION.value: "smarter.apps.backoffice.connection.manifest.brokers.sql_connection.SAMSqlConnectionBroker",
    }
    """The import path of the broker of each of the app's kinds.

    See :mod:`smarter.apps.core.platform.sam.registry`.
    """
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    enabled_setting = "app_connection_enable"
