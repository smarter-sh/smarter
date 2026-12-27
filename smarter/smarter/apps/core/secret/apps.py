"""
Django configuration: how Django loads the secret app.

Django creates a :class:`SecretConfig` when a process starts, and calls its ``ready()`` method after it has loaded the
models of every app. The method registers the broker of the Secret kind, provides
:func:`~smarter.apps.core.secret.utils.resolve_secret` to the other core apps, and connects the app's signal
receivers.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.apps.core.platform.services import RESOLVE_SECRET
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class SecretConfig(SmarterAppConfig):
    """
    The configuration of the secret app: what the rest of the platform receives from it when a process starts.

    Many parts of Smarter need a credential, but few of them import this app. The class makes the app available to the
    others: the manifest API finds the broker of the kind ``Secret``, and the core apps find the function that looks a
    Secret up by name.

    **What it declares**

    - ``sam_brokers``: the broker that applies Secret manifests.
    - ``services``: ``resolve_secret``, which the core apps call through :mod:`smarter.apps.core.platform.services`
      instead of importing this app.
    - ``enabled_setting``: the setting ``app_secret_enable``, which turns the app on and off. If it is false, the
      app's URLs aren't mounted, and its signal receivers aren't connected. The broker and the service are still
      registered.

    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig` does the work.
    """

    name = f"smarter.apps.core.{namespace}"
    sam_brokers = {
        SAMKinds.SECRET.value: "smarter.apps.core.secret.manifest.brokers.secret.SAMSecretBroker",
    }
    """The broker of the kind ``Secret``, which :mod:`smarter.apps.core.platform.sam.registry` finds by the kind."""
    services = {
        RESOLVE_SECRET: "smarter.apps.core.secret.utils.resolve_secret",
    }
    """
    The function with which the other core apps find a Secret by its name.

    They call it through :mod:`smarter.apps.core.platform.services`.
    """
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
    enabled_setting = "app_secret_enable"
