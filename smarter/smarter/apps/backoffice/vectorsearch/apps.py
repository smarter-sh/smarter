"""Django app configuration of the vectorsearch app."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class VectorsearchConfig(SmarterAppConfig):
    """
    Django app configuration of the vectorsearch app.

    It registers the broker of the Vectorsearch kind, and names the setting that turns the app off. See
    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.backoffice.{namespace}"
    sam_brokers = {
        SAMKinds.VECTORSEARCH.value: "smarter.apps.backoffice.vectorsearch.manifest.brokers.vectorsearch.SAMVectorsearchBroker",
    }
    """The brokers of the app's SAM kinds: see :mod:`smarter.apps.core.platform.sam.registry`."""
    tool_locator_prefixes = ("vectorsearch",)
    """The app's resources that an LLM calls as a tool."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    enabled_setting = "app_vectorsearch_enable"
