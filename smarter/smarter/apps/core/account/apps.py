"""Account app configuration."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from smarter_types import SAMKinds

from smarter.apps.core.platform.app_config import SmarterAppConfig
from smarter.common.conf import smarter_settings

from .const import namespace, presentation_app_name


class AccountConfig(SmarterAppConfig):
    """Django app configuration of the Account app.

    See :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.
    """

    name = f"smarter.apps.core.{namespace}"
    sam_brokers = {
        SAMKinds.ACCOUNT.value: "smarter.apps.core.account.manifest.brokers.account.SAMAccountBroker",
        SAMKinds.BUDGET.value: "smarter.apps.core.account.manifest.brokers.budget.SAMBudgetBroker",
        SAMKinds.USER.value: "smarter.apps.core.account.manifest.brokers.user.SAMUserBroker",
    }
    """The brokers of the app's SAM kinds: see :mod:`smarter.apps.core.platform.sam.registry`."""
    verbose_name = format_lazy("{} {}", smarter_settings.platform_branding_app_name, _(presentation_app_name))
