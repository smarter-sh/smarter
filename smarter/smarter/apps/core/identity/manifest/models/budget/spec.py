"""
The ``spec`` section of a Budget manifest: the limits, and the people and resources to which they apply.

Whoever writes a budget answers four questions. How much may be spent, in dollars or in tokens? In what time? What
happens at the limit? And whose spending is it? For example, this budget gives a student and an LLMClient $10 a month,
and $100 in total:

.. code-block:: yaml

    spec:
      config:
        unit: cost              # cost, in USD, or tokens
        period: month           # the billing period of periodicLimit: hour, day, week or month
        periodicLimit: 10.00    # the most that may be spent in a billing period. 0 means no limit.
        absoluteLimit: 100.00   # the most that may be spent in total. 0 means no limit.
        duration: 0             # billing periods after which the budget no longer applies. 0 means never.
        action: block           # block further charges, or warn only
        warningThreshold: 80    # the percentage of a limit at which a warning is sent. 0 means never.
        message: "You have used this month's AI allowance. It renews on the 1st."
      resources:
        - kind: User
          name: student1
        - kind: LLMClient
          name: stackademy_sql
          accountNumber: "3141-5926-5359"   # optional. Defaults to your own account.
        - recordLocator: provider-rc2x       # any resource, by its record locator

**How the limits apply**

1. The budget is attached to each of the resources when the manifest is applied, and counts only what they spend from
   then on.
2. Each has the limits to itself. The student may spend $10 a month, and so may the LLMClient.
3. When the student has spent $8, which is 80 percent, a warning is sent.
4. At $10, Smarter refuses further charges to the student. Their next prompt in the workbench is answered with the
   ``message``, without calling the LLM.
5. On the first day of the next month, the student can continue.

Cost is calculated from the LLMs' prices per million tokens (LLMPrices), and for the servers of a self-hosted LLM
(LLMHostCompute) from their price per hour.

:class:`SAMBudgetSpecConfig` defines the limits, :class:`SAMBudgetSpecResource` one entry of the list, and
:class:`SAMBudgetSpec` the section as a whole.
"""

import os
from decimal import Decimal
from typing import ClassVar, Literal, Optional

from pydantic import Field, model_validator
from smarter_types import SAMKinds

from smarter.apps.core.manifest.models import (
    AbstractSAMSpecBase,
    SmarterBasePydanticModel,
)
from smarter.lib.manifest.exceptions import SAMValidationError

from .const import (
    DEFAULT_WARNING_THRESHOLD,
    MANIFEST_KIND,
    MAX_MESSAGE_LENGTH,
    MAX_RESOURCES,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"

OLD_STATIC_PLUGIN_KIND = "StaticPlugin"
"""
An older spelling of the kind ``Plugin``, which a budget's manifest may still use for a static plugin.

At first, budgets accepted only this one, although the kind of a static plugin is ``Plugin``.
"""

RESOURCE_KINDS = (
    *(kind.value for kind in SAMKinds.BUDGET.references["resources.name"]),
    OLD_STATIC_PLUGIN_KIND,
)
"""
The kinds of resource that a manifest can name by kind and name, instead of by record locator.

They are the kinds to which ``smarter_types`` says that a Budget may refer. ``SmarterAuthToken`` is an API key.
"""


class SAMBudgetSpecConfig(SmarterBasePydanticModel):
    """
    The terms of a budget: how much may be spent, in what time, and what happens when a limit is reached.

    An allowance of $10 a month has a limit per billing period (``periodicLimit``). A project with a fixed price has a
    limit in total (``absoluteLimit``). A budget can have both, for example $10 a month and no more than $100
    altogether. The limits apply separately to each resource in ``spec.resources``, and a limit of 0 means that there is
    none.

    **Fields**

    - ``unit``: ``cost`` for limits in USD, or ``tokens`` for limits in LLM tokens.
    - ``period``: the billing period, ``hour``, ``day``, ``week`` or ``month``. Weeks begin on Monday.
    - ``duration``: the number of billing periods, counted from when the budget is attached, after which it no longer
      applies.
    - ``action``: ``block`` refuses further charges to the resource at a limit, and ``warn`` only reports it.
    - ``warningThreshold``: the percentage of a limit at which Smarter sends a warning, once per billing period.
    - ``message``: the text that a person reads when the budget blocks their request. Without one, they read a
      description of the limit that was reached.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".config"

    unit: Literal["cost", "tokens"] = Field(
        default="cost", description=f"{class_identifier}.unit: what the limits measure: cost in USD, or total tokens."
    )
    period: Literal["hour", "day", "week", "month"] = Field(
        default="month",
        description=f"{class_identifier}.period: the billing period of periodicLimit and duration.",
    )
    periodicLimit: Decimal = Field(
        default=Decimal("0"),
        ge=0,
        max_digits=14,
        decimal_places=2,
        description=(
            f"{class_identifier}.periodicLimit: the most that may be spent in a billing period, in USD to the cent, "
            "or in tokens. 0 means no limit."
        ),
    )
    absoluteLimit: Decimal = Field(
        default=Decimal("0"),
        ge=0,
        max_digits=14,
        decimal_places=2,
        description=(
            f"{class_identifier}.absoluteLimit: the most that may be spent in total, from when the budget is attached, "
            "in USD to the cent, or in tokens. 0 means no limit."
        ),
    )
    duration: int = Field(
        default=0,
        ge=0,
        description=f"{class_identifier}.duration: the billing periods, from when the budget is attached, after which it no longer applies. 0 means never.",
    )
    action: Literal["block", "warn"] = Field(
        default="block",
        description=f"{class_identifier}.action: block further charges when a limit is reached, or only warn.",
    )
    warningThreshold: int = Field(
        default=DEFAULT_WARNING_THRESHOLD,
        ge=0,
        le=100,
        description=f"{class_identifier}.warningThreshold: the percentage of a limit at which a warning is sent. 0 means never.",
    )
    message: Optional[str] = Field(
        default=None,
        max_length=MAX_MESSAGE_LENGTH,
        description=f"{class_identifier}.message: what people are told when the budget blocks their request. Defaults to a description of the limit that was reached.",
    )


class SAMBudgetSpecResource(SmarterBasePydanticModel):
    """
    One entry of a Budget manifest's ``spec.resources``: a resource on which the budget is enforced.

    An entry identifies the resource in one of two ways, never both:

    - **By kind and name**, with an optional ``accountNumber``, which defaults to the account of whoever applies the
      manifest. The ``name`` of an Account is its account number, and that of a User is the username.
    - **By** ``recordLocator``, such as ``llmclient-rc2x``, which identifies any resource.

    A User entry limits what the person spends in that one account. ``apply`` fails if the resource does not exist.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".resources"

    kind: Optional[Literal[RESOURCE_KINDS]] = Field(  # type: ignore[valid-type]
        default=None, description=f"{class_identifier}.kind: the resource's manifest kind, e.g. LLMClient."
    )
    name: Optional[str] = Field(
        default=None,
        description=f"{class_identifier}.name: the resource's name. For an Account, its account number; for a User, the username.",
    )
    accountNumber: Optional[str] = Field(
        default=None,
        description=f"{class_identifier}.accountNumber: the account that the resource belongs to. Defaults to your own.",
    )
    recordLocator: Optional[str] = Field(
        default=None,
        description=f"{class_identifier}.recordLocator: any resource's record locator, e.g. llmclient-rc2x, in place of kind and name.",
    )

    @model_validator(mode="after")
    def validate_identity(self) -> "SAMBudgetSpecResource":
        """
        Check that the entry has either a kind and a name, or a record locator.

        :returns: The entry, unchanged.
        :raises SAMValidationError: If the entry has both, or neither.
        """
        if self.recordLocator:
            if self.kind or self.name:
                raise SAMValidationError("resources: give either kind and name, or recordLocator, not both.")
        elif not (self.kind and self.name):
            raise SAMValidationError("resources: kind and name, or recordLocator, are required.")
        return self


class SAMBudgetSpec(AbstractSAMSpecBase):
    """
    The ``spec`` of a Budget manifest: the limits in ``config``, and the resources to which they apply.

    ``resources`` is the complete list. ``apply`` attaches the budget to each resource in it, and detaches the budget
    from every other, which also unblocks those resources. A budget without resources is valid, and limits nothing until
    some are added.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    config: SAMBudgetSpecConfig = Field(
        ..., description=f"{class_identifier}.config[object]. The limits of the {MANIFEST_KIND}."
    )
    resources: list[SAMBudgetSpecResource] = Field(
        default_factory=list,
        max_length=MAX_RESOURCES,
        description=f"{class_identifier}.resources[list]. The resources that the {MANIFEST_KIND} is enforced on. Resources that are removed from the list are detached.",
    )
