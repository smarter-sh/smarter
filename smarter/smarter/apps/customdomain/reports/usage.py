"""
A CustomDomain's usage reports: the requests and LLM calls of the LLMClients and Proxies that it serves.

A CustomDomain records no requests of its own: the LLMClients and Proxies that are served on it do, in the journal
and in their charges. Its reports, built by :mod:`smarter.lib.reports.engine.usage`, add up the usage of the resources
that use the domain now, and ``sources`` says how much of it was each one's.

A request is counted whichever host it was sent to, the domain's or the platform's own, and a resource that has
moved to another domain takes its past usage with it: the journal records the resource that a request was sent to,
not its host.
"""

from typing import Optional

from django.db.models import CharField, Expression, ExpressionWrapper, F, Model

from smarter.apps.customdomain.models import CustomDomain
from smarter.apps.llmclient.models import LLMClient
from smarter.apps.proxy.models import Proxy
from smarter.lib.reports.engine.usage import ResourceReportKind


class CustomDomainReportKind(ResourceReportKind):
    """What a CustomDomain's reports count: the usage of the LLMClients and Proxies that it serves."""

    kind = "customdomain"
    model = CustomDomain

    def locators(self, resource: Model) -> list[str]:
        """
        The record locators of the LLMClients and Proxies that the domain serves.

        :param resource: The CustomDomain.
        :returns: The locators; none if it serves nothing.
        """
        retval: list[str] = []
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
