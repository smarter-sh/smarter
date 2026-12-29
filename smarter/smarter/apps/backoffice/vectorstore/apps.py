"""The Django app configuration of the vectorstore app, which registers its broker and its feature setting."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class VectorstoreConfig(SmarterAppConfig):
    """
    The configuration of the Django app: its name, its broker, and the setting that enables it.

    See :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.backoffice.{namespace}"
    sam_brokers = {
        SAMKinds.VECTORSTORE.value: "smarter.apps.backoffice.vectorstore.manifest.brokers.vectorstore.SAMVectorstoreBroker",
    }
    """The brokers of the app's SAM kinds: see :mod:`smarter.apps.core.platform.sam.registry`."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    enabled_setting = "app_vectorstore_enable"
