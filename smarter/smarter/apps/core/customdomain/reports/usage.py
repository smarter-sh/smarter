"""
Usage reports: which requests and LLM calls count towards a custom domain.

A custom domain answers no prompts itself. The LLMClients and Proxies that are served on it do, and the journal and
the charges record their usage under their own record locators. :class:`CustomDomainReportKind` therefore gives the
report engine, :mod:`smarter.apps.core.account.reports.engine.usage`, the locators of all of these resources, and the
engine adds up their usage. The report's ``sources`` breakdown shows how much each resource contributed.

The domain's own journal entries are the CLI commands that were sent to it, such as ``apply`` and ``deploy``. The
``commands`` breakdown counts them.

**Limits**

The journal records the resource that a request was sent to, but not the host. Two consequences follow:

- A request counts regardless of whether it was sent to the custom domain or to the platform's own host.
- A resource that moves to another custom domain takes its past usage along, because a report covers the resources
  that use the domain now.
"""

from typing import Optional

from django.db.models import CharField, Expression, ExpressionWrapper, F, Model

from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.core.account.reports.engine.usage import ResourceReportKind
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.frontoffice.llmclient.models import LLMClient


class CustomDomainReportKind(ResourceReportKind):
    """
    The definition of a custom domain's usage reports: how much the applications on one domain are used.

    An organization often serves several applications on one domain, for example a Proxy at ``openai.llm.example.com``
    and another at ``anthropic.llm.example.com``. The reports of the domain answer how many requests and tokens they
    used together, and how much each of them contributed.

    A report kind tells the report engine which usage belongs to a resource. :meth:`locators` selects the usage that
    belongs to a domain, and :meth:`source_column` attributes each charge to the resource that incurred it. The base
    class determines who may read a report: a user who may read the custom domain, or a superuser.

    The module creates one instance, :data:`CUSTOM_DOMAIN_REPORTS`, which each view in
    :mod:`smarter.apps.core.customdomain.api.web.reports.views` passes to the report engine.
    """

    kind = "customdomain"
    model = CustomDomain

    def locators(self, resource: Model) -> list[str]:
        """
        Return the record locators whose journal entries and charges belong to a custom domain.

        :param resource: The CustomDomain.
        :returns: The domain's own locator, followed by those of the LLMClients and of the Proxies that use the
            domain.
        """
        retval: list[str] = [resource.record_locator]  # type: ignore[attr-defined]
        for llmclient in LLMClient.objects.filter(custom_domain_id=resource.pk).order_by("id"):
            retval.append(llmclient.record_locator)
        for proxy in Proxy.objects.filter(custom_domain_id=resource.pk).order_by("id"):
            retval.append(proxy.record_locator)
        return retval

    def source_column(self) -> Optional[Expression]:
        """
        Return the database expression by which the ``sources`` breakdown groups the charges.

        :returns: The locator of the resource that was charged, i.e. an LLMClient or a Proxy on the domain.
        """
        retval = ExpressionWrapper(F("resource_locator"), output_field=CharField())
        return retval


CUSTOM_DOMAIN_REPORTS = CustomDomainReportKind()
"""
The instance of :class:`CustomDomainReportKind` that every view of the custom domain reports uses.

It has no state, so all requests share it.
"""


__all__ = ["CUSTOM_DOMAIN_REPORTS", "CustomDomainReportKind"]
