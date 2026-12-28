"""
Django configuration: how Django loads the Account app.

The Account app defines who uses the platform, and to which account each user belongs. Budgets and charges are part of
it too. Almost every other resource has an owner, so the rest of Smarter depends on this app.

Several of its features happen by themselves when something is saved. For example, a new charge is compared with the
budgets that apply to it. Signal receivers do this, and Django connects a receiver only when its module is imported.
:class:`AccountConfig` ensures that the modules are imported once, when a process starts, after Django has loaded the
models of every app.
"""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.apps.core.platform.services import DELETE_JOURNALED_CHARGES
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class AccountConfig(SmarterAppConfig):
    """
    The configuration of the Account app, whose label is ``account``.

    Django creates one instance per process. The class declares only the app's name: it inherits
    :attr:`~smarter.apps.core.platform.app_config.SmarterAppConfig.ready_modules`, so ``ready()`` imports
    :mod:`~smarter.apps.core.account.receivers` and :mod:`~smarter.apps.core.account.signals`, which connects the app's
    signal receivers. Account is a core app: it has no feature flag, and an operator can't disable it. See
    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.core.{namespace}"
    services = {
        DELETE_JOURNALED_CHARGES: "smarter.apps.core.account.billing.retention.delete_journaled_charges",
    }
    """The functions that the app provides to the apps below it: see :mod:`smarter.apps.core.platform.services`."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
