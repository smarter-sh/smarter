"""This module is used to configure the Smarter identity app."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class IdentityConfig(SmarterAppConfig):
    """Django app configuration of the Identity app, the SAM kinds of the account app's models.

    See :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.core.{namespace}"
    ready_modules = ("receivers", "signals")
    """Its receivers log its brokers' broker_ready signal."""
    sam_brokers = {
        SAMKinds.ACCOUNT.value: "smarter.apps.core.identity.manifest.brokers.account.SAMAccountBroker",
        SAMKinds.BUDGET.value: "smarter.apps.core.identity.manifest.brokers.budget.SAMBudgetBroker",
        SAMKinds.USER.value: "smarter.apps.core.identity.manifest.brokers.user.SAMUserBroker",
    }
    """The brokers of the app's SAM kinds: see :mod:`smarter.apps.core.platform.sam.registry`."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
