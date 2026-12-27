"""
The Django configuration of the customdomain app, and the switch that turns custom domains off.

Custom domains need a cloud account in which Smarter may create DNS zones, and cert-manager in the Kubernetes cluster.
Whoever operates a platform without them, or doesn't want to offer custom domains, can turn the app off by setting the
environment variable ``SMARTER_APP_CUSTOMDOMAIN_ENABLE`` to ``false``.

**How it works**

Django creates a :class:`CustomDomainConfig` when a process starts, and calls its ``ready()`` method after it has
loaded the models of every app. The method:

1. registers :class:`~smarter.apps.core.customdomain.manifest.brokers.custom_domain.SAMCustomDomainBroker` as the
   broker of the CustomDomain kind, so that ``smarter apply`` can find it;
2. imports :mod:`smarter.apps.core.customdomain.receivers`, which connects the app's signal receivers.

**When the app is off**

The first step still happens, so that the CLI's API recognizes the kind and can answer that it is disabled. The second
doesn't. The web console's pages and its API for custom domains are not mounted.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class CustomDomainConfig(SmarterAppConfig):
    """
    The configuration of the customdomain app.

    ``sam_brokers`` names the broker that applies CustomDomain manifests. The setting ``app_customdomain_enable``
    turns the app on and off: when it is false, the broker is still registered, so that the CLI's API can refuse the
    kind by name, but the app's signal receivers are not connected.

    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig` implements the behaviour.
    """

    name = f"smarter.apps.core.{namespace}"
    sam_brokers = {
        SAMKinds.CUSTOM_DOMAIN.value: "smarter.apps.core.customdomain.manifest.brokers.custom_domain.SAMCustomDomainBroker",
    }
    """
    The import path of the broker of each SAM kind that the app provides, by kind.

    The broker is imported when a command first needs it. See :mod:`smarter.apps.core.platform.sam.registry`.
    """
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    enabled_setting = "app_customdomain_enable"
