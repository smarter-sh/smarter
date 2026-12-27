"""
The ``status`` section of a Budget manifest: the limits compared with what has actually been spent.

The rest of the manifest states what may be spent. A few weeks later, an administrator wants to know who is close to the
limit, and a student wants to know why their prompt was refused. ``smarter describe`` answers both with this section. It
has one :class:`SAMBudgetStatusResource` for each person or resource to which the budget applies, and lists only those
that the user who asks may see.

The amounts are not stored in the budget.
:meth:`~smarter.apps.core.identity.manifest.brokers.budget.SAMBudgetBroker.status_for` adds up the charges each time
that the command runs. The section is read-only, and Smarter ignores it in a manifest that is applied.
"""

import datetime
import os
from decimal import Decimal
from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.core.manifest.models import (
    AbstractSAMStatusBase,
    SmarterBasePydanticModel,
)

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMBudgetStatusResource(SmarterBasePydanticModel):
    """
    What one resource has spent against a budget, and whether the budget blocks it now.

    ``describe`` returns one for each resource to which the budget is attached and that the user may see. The amounts
    are in the budget's ``unit``, USD or tokens, and are measured when the command runs.

    **Fields**

    - ``startDate``: when the budget was attached. Earlier spending does not count.
    - ``periodicActual`` and ``periodicPercent``: the spending in the current billing period, and its percentage of
      ``periodicLimit``. The percentage is null if there is no such limit.
    - ``absoluteActual`` and ``absolutePercent``: the same for all spending since ``startDate``, against
      ``absoluteLimit``.
    - ``expiresAt``: when the budget ceases to apply, or null if it has no ``duration``.
    - ``isLocked`` and ``lockReason``: whether the budget refuses further charges to the resource, and which limit was
      reached.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".resources"

    recordLocator: str = Field(description=f"{class_identifier}.recordLocator: the resource's record locator.")
    isActive: bool = Field(description=f"{class_identifier}.isActive: whether the budget is enforced on it.")
    startDate: datetime.datetime = Field(description=f"{class_identifier}.startDate: when the budget was attached.")
    expiresAt: Optional[datetime.datetime] = Field(
        default=None, description=f"{class_identifier}.expiresAt: when the budget's duration ends."
    )
    periodicActual: Decimal = Field(description=f"{class_identifier}.periodicActual: spending this billing period.")
    periodicPercent: Optional[float] = Field(
        default=None, description=f"{class_identifier}.periodicPercent: periodicActual, as a percentage of the limit."
    )
    absoluteActual: Decimal = Field(description=f"{class_identifier}.absoluteActual: spending since startDate.")
    absolutePercent: Optional[float] = Field(
        default=None, description=f"{class_identifier}.absolutePercent: absoluteActual, as a percentage of the limit."
    )
    isLocked: bool = Field(description=f"{class_identifier}.isLocked: whether the budget refuses further charges.")
    lockReason: Optional[str] = Field(
        default=None, description=f"{class_identifier}.lockReason: which limit was reached."
    )


class SAMBudgetStatus(AbstractSAMStatusBase):
    """
    The ``status`` of a Budget manifest: the budget compared with the actual spending of each of its resources.

    ``describe`` returns it for an existing budget, and ``apply`` ignores it. ``resources`` contains only the resources
    whose budgets the user may see, so two users can receive different lists for the same budget. A superuser receives
    all of them.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    resources: list[SAMBudgetStatusResource] = Field(
        default_factory=list,
        description=f"{class_identifier}.resources: the budget versus the actual spending of each resource. Read only.",
    )
