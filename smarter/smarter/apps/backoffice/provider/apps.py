"""
The Django app configuration of the Provider app, ``smarter.apps.backoffice.provider``.

A Provider is an LLM vendor's api that Smarter sends prompts to, e.g. OpenAI's, Anthropic's or a local LLMHost's,
with its base url, api key and models. :class:`ProviderConfig` registers the app with Django, and registers the
broker of its SAM kind, ``Provider``, so that the cli api can apply, get, describe and delete Provider manifests.
The app is turned on or off by the ``app_provider_enable`` setting, like every Smarter app (see
:class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`, which also connects the app's signal receivers when it is ready).
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class ProviderConfig(SmarterAppConfig):
    """Django app configuration of the Provider app.

    See :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.backoffice.{namespace}"
    sam_brokers = {
        SAMKinds.PROVIDER.value: "smarter.apps.backoffice.provider.manifest.brokers.provider.SAMProviderBroker",
    }
    """The brokers of the app's SAM kinds: see :mod:`smarter.apps.core.platform.sam.registry`."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    enabled_setting = "app_provider_enable"
