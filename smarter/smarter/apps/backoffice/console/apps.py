"""
Registers the web console's backend as a Django app.

:class:`ConsoleConfig` also provides the core apps with the functions of the console that they call, e.g. to link to a
resource's page, because a core app must not import a back-office app.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.apps.core.platform.services import (
    BUDGET_SERIES_URL,
    DELETE_WITH_BROKER,
    DEPENDENT_NAMES,
    MANIFEST_DATA,
    RESOURCE_DETAIL_URL,
)
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class ConsoleConfig(SmarterAppConfig):
    """Django app configuration of the web console's backend, whose label is ``console``.

    See :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.backoffice.{namespace}"
    services = {
        RESOURCE_DETAIL_URL: "smarter.apps.backoffice.console.console_pages.resource_detail_url",
        BUDGET_SERIES_URL: "smarter.apps.backoffice.console.console_pages.budget_series_url",
        MANIFEST_DATA: "smarter.apps.backoffice.console.resource_detail.manifest_data",
        DEPENDENT_NAMES: "smarter.apps.backoffice.console.resource_detail.dependent_names",
        DELETE_WITH_BROKER: "smarter.apps.backoffice.console.resource_detail.delete_with_broker",
    }
    """The functions that the web console provides to the core apps: see :mod:`smarter.apps.core.platform.services`."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
