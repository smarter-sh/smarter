"""
A Vectorstore's usage reports: the calls of the Vectorsearches that search it.

A Vectorstore is searched through its Vectorsearches, which LLMs call as tools. Its reports, built by
:mod:`smarter.apps.core.account.reports.engine.usage`, add up the calls of the Vectorsearches that search it now, and
``sources`` says how many were each one's. A Vectorsearch that is moved to another Vectorstore takes its past calls with
it: a charge names the Vectorsearch, not its Vectorstore.
"""

from typing import Optional

from django.db.models import CharField, Expression, ExpressionWrapper, F, Model

from smarter.apps.backoffice.vectorsearch.models import Vectorsearch
from smarter.apps.backoffice.vectorstore.models import VectorstoreMeta
from smarter.apps.core.account.models import ChargeTypes
from smarter.apps.core.account.reports.engine.usage import ToolReportKind


class VectorstoreReportKind(ToolReportKind):
    """What a Vectorstore's reports count: the calls of its Vectorsearches, and the prompts whose LLM made them."""

    kind = "vectorstore"
    model = VectorstoreMeta
    charge_types = (ChargeTypes.TOOL.value,)

    def locators(self, resource: Model) -> list[str]:
        """
        Return the record locators of the Vectorsearches that search the Vectorstore.

        :param resource: The Vectorstore.
        :returns: The locators.
        """
        retval: list[str] = []
        for vectorsearch in Vectorsearch.objects.filter(vectorstore_id=resource.pk).order_by("id"):
            retval.append(vectorsearch.record_locator)
        return retval

    def source_column(self) -> Optional[Expression]:
        """
        Return the expression that groups the calls by the Vectorsearch that they were charged to.

        :returns: The charge's ``resource_locator``, as text.
        """
        retval = ExpressionWrapper(F("resource_locator"), output_field=CharField())
        return retval


VECTORSTORE_REPORTS = VectorstoreReportKind()
"""The definition of the Vectorstore reports, which their views use."""


__all__ = ["VECTORSTORE_REPORTS", "VectorstoreReportKind"]
