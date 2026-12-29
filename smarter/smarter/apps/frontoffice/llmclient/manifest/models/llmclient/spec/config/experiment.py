"""
The ``spec.config.experiment`` section of an LLMClient manifest.

It specifies an A/B test. The control, whose variant is named ``a``, is the LLMClient as its ``spec.config.prompt``
describes it. It is compared with one or more variants, each of which changes some of those settings. There are two
modes:

- ``sideBySide``: a share of the person's messages get two answers, one from the control and one from a variant, and the
  person chooses the better one.
- ``split``: each chat session is assigned to the control or a variant, according to the weights, and the report
  compares the feedback that each received.

Smarter never applies the winner itself. A person reads the report, and changes the manifest.
"""

import os
import re
from typing import ClassVar, Final, Literal, Optional

from pydantic import Field, field_validator, model_validator

from smarter.apps.core.manifest.models import AbstractSAMSpecBase
from smarter.apps.frontoffice.llmclient.const import EXPERIMENT_NAME_MAX_LENGTH
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.const import (
    MANIFEST_KIND,
)
from smarter.lib.manifest.system_role import SMARTER_MAX_SYSTEM_ROLE_LENGTH

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.spec.config.{filename}"
"""The name of this section in the models' error messages."""

CONTROL_VARIANT = "a"
"""The name of the control, which is the LLMClient as its ``spec.config.prompt`` describes it."""

NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
"""The names of experiments and variants: a lower-case letter, then lower-case letters, digits and underscores."""

# Final makes each constant's type its literal value, e.g. Literal["split"], so that it is an ExperimentMode.
SIDE_BY_SIDE: Final = "sideBySide"
"""The mode in which a share of the messages get two answers, of which the person chooses the better one."""

SPLIT: Final = "split"
"""The mode in which each chat session is assigned to the control or one variant."""

ExperimentMode = Literal["sideBySide", "split"]
"""The modes of an experiment: :data:`SIDE_BY_SIDE` or :data:`SPLIT`."""

DEFAULT_SIDE_BY_SIDE_PERCENT = 10
"""The default share of a person's messages that get two answers, in percent."""

TOTAL_WEIGHT = 100
"""The sum of the weights of the control and the variants in a split experiment, in percent."""


def check_name(value: str, what: str) -> str:
    """
    Validate the name of an experiment or a variant.

    :param value: The name.
    :param what: The field that contains it, for the error message, e.g. ``experiment.name``.
    :returns: The name, unchanged.
    :raises ValueError: If the name doesn't match :data:`NAME_PATTERN`.
    """
    if not NAME_PATTERN.match(value):
        raise ValueError(
            f"{what} '{value}' must start with a lower-case letter, followed by lower-case letters, digits and "
            "underscores, e.g. luna_vs_sol."
        )
    return value


class SAMLLMClientSpecConfigExperimentPrompt(AbstractSAMSpecBase):
    """
    The prompt settings that a variant of an experiment changes.

    The settings of ``spec.config.prompt`` that a variant changes. Every setting that it leaves out is the control's.

    Example::

        prompt:
          defaultModel: gpt-6-sol
          defaultTemperature: 0.3
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".variants.prompt"

    provider: Optional[str] = Field(
        default=None,
        description="The variant's LLM provider. Example: openai.",
    )
    defaultModel: Optional[str] = Field(
        default=None,
        description="The variant's model. Example: gpt-6-sol.",
    )
    defaultSystemRole: Optional[str] = Field(
        default=None,
        max_length=SMARTER_MAX_SYSTEM_ROLE_LENGTH,
        description=("The variant's system prompt, in place of the " "control's whole system prompt."),
    )
    defaultTemperature: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="The variant's temperature. Example: 0.3.",
    )
    defaultMaxTokens: Optional[int] = Field(
        default=None,
        ge=1,
        description=("The most tokens of the variant's answers. " "Example: 1024."),
    )

    @model_validator(mode="after")
    def changes_something(self) -> "SAMLLMClientSpecConfigExperimentPrompt":
        """
        Reject a variant that changes no setting, because it would be identical to the control.

        :returns: The variant's settings, unchanged.
        :raises ValueError: If every setting is left out.
        """
        changed = self.model_dump(exclude_none=True)
        if not changed:
            raise ValueError(
                "experiment.variants.prompt changes nothing: give it at least one of provider, defaultModel, "
                "defaultSystemRole, defaultTemperature and defaultMaxTokens."
            )
        return self


class SAMLLMClientSpecConfigExperimentVariant(AbstractSAMSpecBase):
    """
    One variant of an experiment, and its share of the conversations.

    Example::

        - name: b
          weight: 50
          prompt:
            defaultModel: gpt-6-sol
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".variants"

    name: str = Field(
        ...,
        max_length=EXPERIMENT_NAME_MAX_LENGTH,
        description=(
            "The variant's name, which the report shows. Any name but "
            f"'{CONTROL_VARIANT}', the control's. Example: b."
        ),
    )
    weight: Optional[int] = Field(
        default=None,
        ge=1,
        le=TOTAL_WEIGHT - 1,
        description=(
            "The percentage of new chat sessions that the variant answers. The control answers the rest. "
            "Only in a split experiment. Example: 50."
        ),
    )
    prompt: SAMLLMClientSpecConfigExperimentPrompt = Field(
        ...,
        description=(
            "The settings of spec.config.prompt that the variant "
            "changes: provider, defaultModel, defaultSystemRole, defaultTemperature and defaultMaxTokens."
        ),
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        """
        Validate the variant's name.

        :param value: The name.
        :returns: The name, unchanged.
        :raises ValueError: If the name doesn't match :data:`NAME_PATTERN`, or is :data:`CONTROL_VARIANT`.
        """
        check_name(value, "experiment.variants.name")
        if value == CONTROL_VARIANT:
            raise ValueError(
                f"experiment.variants.name '{CONTROL_VARIANT}' is the control's name, the LLMClient as its "
                "spec.config.prompt describes it. Give the variant another name, e.g. b."
            )
        return value


class SAMLLMClientSpecConfigExperimentSideBySide(AbstractSAMSpecBase):
    """
    How many messages of a side-by-side experiment are answered twice.

    Example::

        sideBySide:
          percent: 10
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".sideBySide"

    percent: int = Field(
        default=DEFAULT_SIDE_BY_SIDE_PERCENT,
        ge=1,
        le=100,
        description=(
            "The share of a person's messages, in percent, that get two "
            "answers to choose from. Each of them costs about twice as much as a message with one answer. "
            f"{DEFAULT_SIDE_BY_SIDE_PERCENT} by default. Example: 10."
        ),
    )


class SAMLLMClientSpecConfigExperiment(AbstractSAMSpecBase):
    """
    An A/B test, which compares variants of the LLMClient's prompt settings.

    Example::

        experiment:
          name: luna_vs_sol
          mode: split
          variants:
            - name: b
              weight: 50
              prompt:
                defaultModel: gpt-6-sol
                defaultTemperature: 0.3
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    name: str = Field(
        ...,
        max_length=EXPERIMENT_NAME_MAX_LENGTH,
        description=(
            "The experiment's name. A new name starts a new experiment, "
            "whose results are counted from the start, and the old experiment's results stay readable. "
            "Example: luna_vs_sol."
        ),
    )
    mode: ExperimentMode = Field(
        ...,
        description=(
            f"'{SIDE_BY_SIDE}': a share of the person's messages get two "
            "answers, the control's and a variant's, unnamed and in random order, and the person picks the better one. "
            f"'{SPLIT}': each new chat session is answered by the control or one variant, chosen by the variants' "
            "weights, and keeps it."
        ),
    )
    sideBySide: Optional[SAMLLMClientSpecConfigExperimentSideBySide] = Field(
        default=None,
        description="How many messages are answered twice. Only with a side-by-side experiment.",
    )
    variants: list[SAMLLMClientSpecConfigExperimentVariant] = Field(
        ...,
        min_length=1,
        description=(
            "The variants that the control is compared with. Side by "
            "side, each sampled message compares the control with one of them, chosen at random."
        ),
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        """
        Validate the experiment's name.

        :param value: The name.
        :returns: The name, unchanged.
        :raises ValueError: If the name doesn't match :data:`NAME_PATTERN`.
        """
        return check_name(value, "experiment.name")

    @model_validator(mode="after")
    def validate_variants(self) -> "SAMLLMClientSpecConfigExperiment":
        """
        Validate the names of the variants, and the settings that apply to only one of the modes.

        :returns: The experiment, unchanged.
        :raises ValueError: If two variants have the same name, a variant of a side-by-side experiment has a weight, or
            a split experiment has ``sideBySide``, a variant without a weight, or weights that leave nothing for the
            control.
        """
        names: list[str] = []
        for variant in self.variants:
            if variant.name in names:
                raise ValueError(f"experiment.variants: two variants are named '{variant.name}'.")
            names.append(variant.name)
        if self.mode == SIDE_BY_SIDE:
            for variant in self.variants:
                if variant.weight is not None:
                    raise ValueError(
                        f"experiment.variants: '{variant.name}' has a weight, which only a split experiment uses. "
                        "Leave it out, or set mode: split."
                    )
            return self
        if self.sideBySide is not None:
            raise ValueError("experiment.sideBySide applies to mode: sideBySide only. Leave it out of a split.")
        total = 0
        for variant in self.variants:
            if variant.weight is None:
                raise ValueError(
                    f"experiment.variants: '{variant.name}' needs a weight in a split experiment: the share of new "
                    "chat sessions, in percent, that it answers."
                )
            total += variant.weight
        if total >= TOTAL_WEIGHT:
            raise ValueError(
                f"experiment.variants: the weights add up to {total}, which leaves the control nothing. The control "
                f"answers {TOTAL_WEIGHT} minus the variants' weights, so keep their total under {TOTAL_WEIGHT}."
            )
        return self

    def control_weight(self) -> int:
        """
        Return the percentage of new chat sessions that a split experiment assigns to the control.

        :returns: :data:`TOTAL_WEIGHT` minus the weights of the variants.
        """
        total = 0
        for variant in self.variants:
            total += variant.weight or 0
        weight = TOTAL_WEIGHT - total
        return weight

    def side_by_side_percent(self) -> int:
        """
        Return the percentage of a person's messages that get two answers in a side-by-side experiment.

        :returns: ``sideBySide.percent``, or :data:`DEFAULT_SIDE_BY_SIDE_PERCENT` without the section.
        """
        if self.sideBySide is None:
            return DEFAULT_SIDE_BY_SIDE_PERCENT
        return self.sideBySide.percent

    def variant_named(self, name: str) -> Optional[SAMLLMClientSpecConfigExperimentVariant]:
        """
        Return the variant with a name.

        :param name: The name of the variant.
        :returns: The variant, or None for the control, and for a variant that the experiment no longer has.
        """
        for variant in self.variants:
            if variant.name == name:
                return variant
        return None


__all__ = [
    "CONTROL_VARIANT",
    "SIDE_BY_SIDE",
    "SPLIT",
    "SAMLLMClientSpecConfigExperiment",
    "SAMLLMClientSpecConfigExperimentPrompt",
    "SAMLLMClientSpecConfigExperimentSideBySide",
    "SAMLLMClientSpecConfigExperimentVariant",
]
