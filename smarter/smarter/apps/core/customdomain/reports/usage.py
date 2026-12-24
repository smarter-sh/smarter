"""
A CustomDomain's usage reports: the requests and LLM calls of the LLMClients and Proxies that it serves.

A CustomDomain answers no prompts of its own: the LLMClients and Proxies that are served on it do, in the journal
and in their charges. Its reports, built by :mod:`smarter.apps.core.account.reports.engine.usage`, add up the usage of the resources
that use the domain now, and ``sources`` says how much of it was each one's. Its own journal entries are the cli
commands sent to it, e.g. its ``apply`` and ``deploy``, which its ``commands`` breakdown counts.

A request is counted whichever host it was sent to, the domain's or the platform's own, and a resource that has
moved to another domain takes its past usage with it: the journal records the resource that a request was sent to,
not its host.
"""

from typing import Optional

from django.db.models import CharField, Expression, ExpressionWrapper, F, Model

from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.core.account.reports.engine.usage import ResourceReportKind
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.frontoffice.llmclient.models import LLMClient


class CustomDomainReportKind(ResourceReportKind):
    """What a CustomDomain's reports count: the usage of the LLMClients and Proxies that it serves."""

    kind = "customdomain"
    model = CustomDomain

    def locators(self, resource: Model) -> list[str]:
        """
        The domain's own record locator, then those of the LLMClients and Proxies that it serves.

        The domain's own journal entries are the cli commands sent to it, e.g. its ``apply``.

        :param resource: The CustomDomain.
        :returns: The locators.
        """
        retval: list[str] = [resource.record_locator]  # type: ignore[attr-defined]
        for llmclient in LLMClient.objects.filter(custom_domain_id=resource.pk).order_by("id"):
            retval.append(llmclient.record_locator)
        for proxy in Proxy.objects.filter(custom_domain_id=resource.pk).order_by("id"):
            retval.append(proxy.record_locator)
        return retval

    def source_column(self) -> Optional[Expression]:
        """The LLMClient or Proxy that the call was charged to: the domain's resource that made it."""
        retval = ExpressionWrapper(F("resource_locator"), output_field=CharField())
        return retval


CUSTOM_DOMAIN_REPORTS = CustomDomainReportKind()
"""The CustomDomain reports' kind."""


__all__ = ["CUSTOM_DOMAIN_REPORTS", "CustomDomainReportKind"]
