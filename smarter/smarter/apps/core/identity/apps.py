"""
Django configuration: how Django loads the Identity app.

The Identity app lets administrators manage accounts, users and budgets with manifests. When the API receives a manifest
of one of these kinds, it looks up the broker of the kind in a registry, so the brokers must be registered before the
first request.

Django creates an :class:`IdentityConfig` when a process starts, and calls its ``ready()`` method after it has loaded
the models of every app. The method registers the three brokers, and connects the receiver that logs their activity.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class IdentityConfig(SmarterAppConfig):
    """
    The configuration of the Identity app, of which Django creates one instance in each process.

    The class only declares what the app contributes to the platform. Its base class,
    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`, does the work in ``ready()``:

    - :attr:`sam_brokers`: the brokers of the kinds Account, Budget and User. They are registered by their dotted paths,
      so that starting a process doesn't import them.
    - :attr:`ready_modules`: the modules that connect the receiver of the brokers' ``broker_ready`` signal.

    The app has no feature flag, so it is always enabled.
    """

    name = f"smarter.apps.core.{namespace}"
    ready_modules = ("receivers", "signals")
    """
    The modules to import when Django is ready.

    Importing them connects the receiver that logs the brokers' ``broker_ready`` signal.
    """
    sam_brokers = {
        SAMKinds.ACCOUNT.value: "smarter.apps.core.identity.manifest.brokers.account.SAMAccountBroker",
        SAMKinds.BUDGET.value: "smarter.apps.core.identity.manifest.brokers.budget.SAMBudgetBroker",
        SAMKinds.USER.value: "smarter.apps.core.identity.manifest.brokers.user.SAMUserBroker",
    }
    """
    The broker of each of the app's SAM kinds, as a dotted path.

    See :mod:`smarter.apps.core.platform.sam.registry`.
    """
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
