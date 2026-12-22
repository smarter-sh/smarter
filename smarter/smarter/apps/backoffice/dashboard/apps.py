"""Django app configuration for the dashboard app."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from smarter.apps.core.platform.services import (
    BUDGET_SERIES_URL,
    DELETE_WITH_BROKER,
    DEPENDENT_NAMES,
    MANIFEST_DATA,
    RESOURCE_DETAIL_URL,
)
from smarter.common.conf import smarter_settings
from smarter.lib.django.apps import SmarterAppConfig

from .const import namespace, presentation_app_name


class WebPlatformConfig(SmarterAppConfig):
    """Django app configuration of the Dashboard app.

    See :class:`~smarter.lib.django.apps.SmarterAppConfig`.
    """

    name = f"smarter.apps.backoffice.{namespace}"
    services = {
        RESOURCE_DETAIL_URL: "smarter.apps.backoffice.dashboard.console_pages.resource_detail_url",
        BUDGET_SERIES_URL: "smarter.apps.backoffice.dashboard.console_pages.budget_series_url",
        MANIFEST_DATA: "smarter.apps.backoffice.dashboard.resource_detail.manifest_data",
        DEPENDENT_NAMES: "smarter.apps.backoffice.dashboard.resource_detail.dependent_names",
        DELETE_WITH_BROKER: "smarter.apps.backoffice.dashboard.resource_detail.delete_with_broker",
    }
    """The functions that the dashboard provides to the core apps: see :mod:`smarter.apps.core.platform.services`."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
