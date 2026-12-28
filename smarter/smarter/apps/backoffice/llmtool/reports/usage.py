"""
The usage reports of LLM tools: plugins, and Extensions.

When an LLM calls a plugin, the call is charged to the plugin (its
:class:`~smarter.apps.backoffice.llmtool.models.PluginMeta`), and when it calls an Extension's tool, to the
:class:`~smarter.apps.backoffice.llmtool.models.Extension`, with the tokens of the LLM call that called it and the
journal key of the prompt. The reports are built from those charges and the prompts' journal entries, by
:mod:`smarter.apps.core.account.reports.engine.usage`: a tool's calls, the prompts that made them, which of them failed,
who made them, and through which LLMClients (``sources``), Providers and models.

Extensions' calls are charged since the release that added these reports; earlier calls were not, so they are in no
report.
"""

from django.db.models import Model, Q, QuerySet

from smarter.apps.backoffice.llmtool.models import Extension, PluginMeta
from smarter.apps.core.account.models import ChargeTypes, UserProfile
from smarter.apps.core.account.reports.engine.usage import ToolReportKind


class PluginReportKind(ToolReportKind):
    """What a plugin's reports count: its calls, and the prompts whose LLM made them."""

    kind = "llmtool"
    model = PluginMeta
    charge_types = (ChargeTypes.PLUGIN.value,)


class ExtensionReportKind(ToolReportKind):
    """What an Extension's reports count: the calls of its tools, and the prompts whose LLM made them."""

    kind = "extension"
    model = Extension
    lookup_field = "slug"
    charge_types = (ChargeTypes.TOOL.value,)

    def readable(self, user_profile: UserProfile) -> QuerySet:
        """
        Return the Extensions that a user may see: every one for a superuser, else those available to their account.

        :param user_profile: The user's profile.
        :returns: The Extensions.
        """
        user = user_profile.user
        if user.is_superuser:
            return Extension.objects.all()
        available = Q(all_accounts=True) | Q(accounts=user_profile.account)
        retval = Extension.objects.filter(available).distinct()
        return retval

    def name_of(self, resource: Model) -> str:
        """
        Return an Extension's display name.

        :param resource: The Extension.
        :returns: The name, or an empty string if it has none.
        """
        retval = str(getattr(resource, "display_name", ""))
        return retval


PLUGIN_REPORTS = PluginReportKind()
"""The plugin reports' kind."""

EXTENSION_REPORTS = ExtensionReportKind()
"""The Extension reports' kind."""


__all__ = ["EXTENSION_REPORTS", "PLUGIN_REPORTS", "ExtensionReportKind", "PluginReportKind"]
