"""
The Budget manifest: the description of a spending limit in YAML, with the people and resources to which it applies.

LLM providers charge for every token, so whoever operates a platform decides how much may be spent, and by whom. A
manifest records the decision: each student may spend $10 a month, or a client's project $10,000 in total. Because it
lists the students, adding one to the course is a change of one line, which can be reviewed and applied again.

:class:`SAMBudget` is the manifest as a whole. Its three sections are in the modules beside this one: ``metadata``,
``spec`` and ``status``. :class:`~smarter.apps.core.identity.manifest.brokers.budget.SAMBudgetBroker` builds it, either
from the manifest that a client sends, or from a budget in the database.
"""

from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import AbstractSAMBase
from smarter.lib.manifest.enum import SAMKeys

from .const import MANIFEST_KIND
from .metadata import SAMBudgetMetadata
from .spec import SAMBudgetSpec
from .status import SAMBudgetStatus

MODULE_IDENTIFIER = MANIFEST_KIND


class SAMBudget(AbstractSAMBase):
    """
    The manifest of a budget: how much may be spent, over what time, and by whom.

    A budget might be an allowance of $10 a month for each student of a course, a limit of $10,000 for a client's
    project, or a rate limit of 50,000 tokens an hour for an application. It is a policy, not a pot of money: each
    person or resource to which it applies has the whole limit to itself.

    ``smarter apply`` creates or changes the budget that a manifest describes, which only a superuser may do. ``smarter
    describe`` returns its manifest, with what has been spent so far. For example:

    .. code-block:: yaml

        apiVersion: smarter.sh/v1
        kind: Budget
        metadata:
          name: biology_101_allowance
          description: Each student may spend $10 a month.
          version: 1.0.0
        spec:
          config:
            unit: cost
            period: month
            periodicLimit: 10.00
            action: block
          resources:
            - kind: User
              name: student1

    **Fields**

    - ``metadata``: the budget's name, which is unique on the platform, and what the budget is for.
    - ``spec``: the limits, in ``config``, and the people and resources to which they apply, in ``resources``.
    - ``status``: what each of the resources has spent, and whether the budget blocks it now. It is read-only, and
      ignored in a manifest that is applied.

    A user who isn't a superuser can describe only a budget that applies to them, or to something whose budgets they may
    see.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    metadata: SAMBudgetMetadata = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.METADATA.value}[obj]: Required, the {MANIFEST_KIND} metadata.",
    )
    spec: SAMBudgetSpec = Field(
        ...,
        description=f"{class_identifier}.{SAMKeys.SPEC.value}[obj]: Required, the {MANIFEST_KIND} specification.",
    )
    status: Optional[SAMBudgetStatus] = Field(
        default=None,
        description=f"{class_identifier}.{SAMKeys.STATUS.value}[obj]: Optional, Read-only. Stateful status information about the {MANIFEST_KIND}.",
    )
