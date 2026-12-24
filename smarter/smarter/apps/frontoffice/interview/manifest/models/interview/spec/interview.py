"""Smarter API Manifest - Interview.spec: the mode, its sections and the steps, and how the steps connect."""

from typing import ClassVar, Literal, Optional

from pydantic import ConfigDict, Field, model_validator

from smarter.apps.core.manifest.models import AbstractSAMOwnedSpecBase
from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewMode,
)
from smarter.lib.manifest.exceptions import SAMValidationError

from ..const import (
    END,
    MANIFEST_KIND,
    MAX_STEPS,
)
from ..graph import find_loop, following_steps, reachable_steps
from .base import (
    ATTEST,
    ATTESTATION,
    CART,
    CHECK,
    CHECKLIST,
    MODES_OF_STEP_TYPE,
    MODULE_IDENTIFIER,
    ORDER,
    OUTCOME,
    POLL,
    SUBMITTING_MODES,
    TRIAGE,
)
from .sections import (
    SAMInterviewSpecOrder,
    SAMInterviewSpecPoll,
    SAMInterviewSpecQuiz,
    SAMInterviewSpecQuote,
    SAMInterviewSpecSubmit,
)
from .step import SAMInterviewSpecStep


class SAMInterviewSpec(AbstractSAMOwnedSpecBase):
    """Smarter API Interview Manifest Interview.spec."""

    model_config = ConfigDict(extra="forbid")

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    mode: Literal[tuple(SAMInterviewMode.all())] = Field(  # type: ignore[valid-type]
        ...,
        description=f"{class_identifier}.mode[str]: what the {MANIFEST_KIND} is for. One of: {SAMInterviewMode.all()}.",
    )
    start: Optional[str] = Field(
        default=None,
        description=f"{class_identifier}.start[str]: the name of the first step. Defaults to the first one of steps.",
    )
    quiz: Optional[SAMInterviewSpecQuiz] = Field(
        default=None,
        description=f"{class_identifier}.quiz[object]: the rules of a quiz. Only for mode: quiz.",
    )
    order: Optional[SAMInterviewSpecOrder] = Field(
        default=None,
        description=(
            f"{class_identifier}.order[object]: the currency of an order, or the Catalog that its cart sells from. "
            "Only for mode: order."
        ),
    )
    poll: Optional[SAMInterviewSpecPoll] = Field(
        default=None,
        description=f"{class_identifier}.poll[object]: when a poll shows its totals. Only for mode: poll.",
    )
    submit: Optional[SAMInterviewSpecSubmit] = Field(
        default=None,
        description=(
            f"{class_identifier}.submit[object]: the tool that receives the record when the person finishes. "
            f"Only for modes {', '.join(SUBMITTING_MODES)}. Without it, the record is only saved."
        ),
    )
    quote: Optional[SAMInterviewSpecQuote] = Field(
        default=None,
        description=(
            f"{class_identifier}.quote[object]: the tool that prices an order's fees and taxes before the person "
            "confirms it. Only for mode: order. Without it, the person confirms the order's total."
        ),
    )
    steps: list[SAMInterviewSpecStep] = Field(
        ...,
        min_length=1,
        max_length=MAX_STEPS,
        description=f"{class_identifier}.steps[list]: what the {MANIFEST_KIND} shows and asks. At most {MAX_STEPS}.",
    )

    @property
    def first_step(self) -> str:
        """The name of the step that the Interview starts with."""
        return self.start or self.steps[0].name

    @model_validator(mode="after")
    def validate_mode(self) -> "SAMInterviewSpec":
        """
        Validate that a quiz scores something, and that a survey scores nothing.

        :returns: The spec.
        :raises SAMValidationError: If it doesn't.
        """
        self.validate_mode_sections()
        self.validate_step_types()
        scored_steps = [step.name for step in self.steps if step.is_scored]
        if self.mode == SAMInterviewMode.QUIZ.value:
            if not scored_steps:
                raise SAMValidationError("steps: a quiz needs at least one step with correct or rubric.")
            return self
        if self.quiz is not None:
            raise SAMValidationError("quiz: is only for mode: quiz.")
        if scored_steps:
            raise SAMValidationError(f"step {scored_steps[0]}: correct and rubric are only for mode: quiz.")
        return self

    def validate_mode_sections(self) -> None:
        """
        Validate that the spec has only the sections of its mode.

        :raises SAMValidationError: If it has the section of another mode, submit in a mode that submits nothing, or
            quote outside an order.
        """
        if self.order is not None and self.mode != ORDER:
            raise SAMValidationError("order: is only for mode: order.")
        if self.poll is not None and self.mode != POLL:
            raise SAMValidationError("poll: is only for mode: poll.")
        if self.submit is not None and self.mode not in SUBMITTING_MODES:
            raise SAMValidationError(f"submit: is only for modes {', '.join(SUBMITTING_MODES)}.")
        if self.quote is not None and self.mode != ORDER:
            raise SAMValidationError("quote: is only for mode: order.")

    def validate_step_types(self) -> None:
        """
        Validate that each step's type, and prices, fit the mode, and that the mode has the steps that it needs.

        :raises SAMValidationError: If a step's type belongs to another mode, an option has a price outside an order,
            or a triage has no outcome, an attestation no attest step, a checklist no check, or an order no prices.
        """
        types = set()
        for step in self.steps:
            types.add(step.type)
            modes = MODES_OF_STEP_TYPE.get(step.type)
            if modes is not None and self.mode not in modes:
                raise step.error(f"{step.type} steps are only for mode: {' or '.join(modes)}.")
            if step.has_prices and self.mode != ORDER:
                raise step.error("options with a price are only for mode: order.")
        needed = {TRIAGE: OUTCOME, ATTESTATION: ATTEST, CHECKLIST: CHECK}
        step_type = needed.get(self.mode)
        if step_type is not None and step_type not in types:
            raise SAMValidationError(f"steps: a {self.mode} needs at least one {step_type} step.")
        if self.mode == ORDER:
            self.validate_order_steps()

    def validate_order_steps(self) -> None:
        """
        Validate that an order sells something: from a Catalog, in one cart step, or from options with prices.

        :raises SAMValidationError: If a cart step has no Catalog, a Catalog has no cart step or more than one, an
            order with a Catalog sets its own currency, or an order without one has no options with prices.
        """
        carts = []
        has_prices = False
        for step in self.steps:
            if step.type == CART:
                carts.append(step.name)
            if step.has_prices:
                has_prices = True
        catalog = None
        if self.order is not None:
            catalog = self.order.catalog
        if carts and catalog is None:
            raise SAMValidationError(f"step {carts[0]}: a cart needs order.catalog, the Catalog that it sells from.")
        if catalog is not None:
            if len(carts) != 1:
                raise SAMValidationError("steps: an order with a catalog has exactly one cart step.")
            if self.order is not None and self.order.currency is not None:
                raise SAMValidationError(
                    "order: an order with a catalog takes the Catalog's currency: leave currency out."
                )
            return
        if not has_prices:
            raise SAMValidationError(
                "steps: an order needs order.catalog and a cart step, or a multipleChoice whose options have prices."
            )

    @model_validator(mode="after")
    def validate_paths(self) -> "SAMInterviewSpec":
        """
        Validate that every step can be reached, and that every path finishes.

        :returns: The spec.
        :raises SAMValidationError: If two steps have the same name, ``start`` or a ``goTo`` names no step, a path loops,
            or a step can't be reached.
        """
        names = [step.name for step in self.steps]
        for name in names:
            if names.count(name) > 1:
                raise SAMValidationError(f"steps: more than one step is named {name}.")
        if self.first_step not in names:
            raise SAMValidationError(f"start: there is no step named {self.first_step}.")
        for step in self.steps:
            for rule in step.next:
                if rule.goTo != END and rule.goTo not in names:
                    raise step.error(f"next: goTo: there is no step named {rule.goTo}.")

        following = following_steps(self.steps)
        loop = find_loop(following)
        if loop:
            path = " -> ".join(loop)
            raise SAMValidationError(f"steps: {path} is a loop, so the {MANIFEST_KIND} could never finish.")
        reachable = reachable_steps(following, self.first_step)
        unreachable = [name for name in names if name not in reachable]
        if unreachable:
            raise SAMValidationError(f"steps: no path from {self.first_step} leads to {', '.join(unreachable)}.")
        return self


__all__ = ["SAMInterviewSpec"]
