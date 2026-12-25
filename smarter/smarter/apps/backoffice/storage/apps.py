"""Django app configuration for the storage app."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class StorageConfig(SmarterAppConfig):
    """
    Django app configuration for the storage app.

    See :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.backoffice.{namespace}"
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    enabled_setting = "app_storage_enable"
    sam_brokers = {
        SAMKinds.DATABASE.value: "smarter.apps.backoffice.storage.manifest.brokers.database.SAMDatabaseBroker",
        SAMKinds.FILE_STORE.value: "smarter.apps.backoffice.storage.manifest.brokers.file_store.SAMFileStoreBroker",
    }
    """The broker class of each of the app's SAM kinds.

    See :mod:`smarter.apps.core.platform.sam.registry`.
    """
    ready_modules = ("receivers",)
    """The modules imported by :meth:`ready`, which registers the app's signal receivers."""
