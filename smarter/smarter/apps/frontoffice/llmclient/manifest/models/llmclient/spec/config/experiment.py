"""
Smarter API Manifest - LLMClient.spec.config.experiment.

An A/B test of an LLMClient: the LLMClient as it is, the control, whose variant is named ``a``, against one or more
variants, each of which changes a few settings of ``spec.config.prompt``. Side by side, a share of the person's
messages get two answers, the control's and a variant's, and the person picks the better one. Split, each chat session
is answered by one of them, chosen by weight, and the report compares how people liked each.

Smarter never applies a winner itself: a person reads the report, and changes the manifest.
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

CONTROL_VARIANT = "a"
"""The name of the control: the LLMClient as its ``spec.config.prompt`` describes it."""

NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
"""A name of an experiment or a variant: a lower-case letter, then lower-case letters, digits and underscores."""

# Final makes each constant's type its literal value, e.g. Literal["split"], so that it is an ExperimentMode.
SIDE_BY_SIDE: Final = "sideBySide"
SPLIT: Final = "split"
ExperimentMode = Literal["sideBySide", "split"]

DEFAULT_SIDE_BY_SIDE_PERCENT = 10
"""The share of a person's messages that get two answers, by default."""

TOTAL_WEIGHT = 100
"""The weights of a split experiment's variants and its control add up to this."""


def check_name(value: str, what: str) -> str:
    """
    Return a name of an experiment or a variant, if it is one.

    :param value: The name.
    :param what: What it names, for the error, e.g. "experiment.name".
    :returns: The name.
    :raises ValueError: If it isn't a lower-case letter followed by lower-case letters, digits and underscores.
    """
    if not NAME_PATTERN.match(value):
        raise ValueError(
            f"{what} '{value}' must start with a lower-case letter, followed by lower-case letters, digits and "
            "underscores, e.g. luna_vs_sol."
        )
    return value


class SAMLLMClientSpecConfigExperimentPrompt(AbstractSAMSpecBase):
    """
    Smarter API LLMClient Manifest LLMClient.spec.config.experiment.variants.prompt.

    The settings of ``spec.config.prompt`` that a variant changes. Every setting that it leaves out is the control's.

    Example::

        prompt:
          defaultModel: gpt-6-sol
          defaultTemperature: 0.3
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".variants.prompt"

    provider: Optional[str] = Field(
        default=None,
        description=f"{class_identifier}.provider[str]. Optional. The variant's LLM provider. Example: openai.",
    )
    defaultModel: Optional[str] = Field(
        default=None,
        description=f"{class_identifier}.defaultModel[str]. Optional. The variant's model. Example: gpt-6-sol.",
    )
    defaultSystemRole: Optional[str] = Field(
        default=None,
        max_length=SMARTER_MAX_SYSTEM_ROLE_LENGTH,
        description=(
            f"{class_identifier}.defaultSystemRole[str]. Optional. The variant's system prompt, in place of the "
            "control's whole system prompt."
        ),
    )
    defaultTemperature: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description=f"{class_identifier}.defaultTemperature[float]. Optional. The variant's temperature. Example: 0.3.",
    )
    defaultMaxTokens: Optional[int] = Field(
        default=None,
        ge=1,
        description=(
            f"{class_identifier}.defaultMaxTokens[int]. Optional. The most tokens of the variant's answers. "
            "Example: 1024."
        ),
    )

    @model_validator(mode="after")
    def changes_something(self) -> "SAMLLMClientSpecConfigExperimentPrompt":
        """
        Check that the variant changes at least one setting.

        :raises ValueError: If every setting is left out, which would make the variant the control.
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
    Smarter API LLMClient Manifest LLMClient.spec.config.experiment.variants.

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
            f"{class_identifier}.name[str]. Required. The variant's name, which the report shows. Any name but "
            f"'{CONTROL_VARIANT}', the control's. Example: b."
        ),
    )
    weight: Optional[int] = Field(
        default=None,
        ge=1,
        le=TOTAL_WEIGHT - 1,
        description=(
            f"{class_identifier}.weight[int]. Required in a split experiment, and not used side by side. The share of "
            f"new chat sessions, in percent, that the variant answers. The control answers the rest. Example: 50."
        ),
    )
    prompt: SAMLLMClientSpecConfigExperimentPrompt = Field(
        ...,
        description=(
            f"{class_identifier}.prompt[object]. Required. The settings of spec.config.prompt that the variant "
            "changes: provider, defaultModel, defaultSystemRole, defaultTemperature and defaultMaxTokens."
        ),
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        """
        Check the variant's name.

        :raises ValueError: If it isn't a name, or is the control's.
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
    Smarter API LLMClient Manifest LLMClient.spec.config.experiment.sideBySide.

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
            f"{class_identifier}.percent[int]. Optional. The share of a person's messages, in percent, that get two "
            "answers to choose from. Each of them costs about twice as much as a message with one answer. "
            f"{DEFAULT_SIDE_BY_SIDE_PERCENT} by default. Example: 10."
        ),
    )


class SAMLLMClientSpecConfigExperiment(AbstractSAMSpecBase):
    """
    Smarter API LLMClient Manifest LLMClient.spec.config.experiment.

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
            f"{class_identifier}.name[str]. Required. The experiment's name. A new name starts a new experiment, "
            "whose results are counted from the start, and the old experiment's results stay readable. "
            "Example: luna_vs_sol."
        ),
    )
    mode: ExperimentMode = Field(
        ...,
        description=(
            f"{class_identifier}.mode[str]. Required. '{SIDE_BY_SIDE}': a share of the person's messages get two "
            "answers, the control's and a variant's, unnamed and in random order, and the person picks the better one. "
            f"'{SPLIT}': each new chat session is answered by the control or one variant, chosen by the variants' "
            "weights, and keeps it."
        ),
    )
    sideBySide: Optional[SAMLLMClientSpecConfigExperimentSideBySide] = Field(
        default=None,
        description=(
            f"{class_identifier}.sideBySide[object]. Optional, side by side only. How many messages get two answers."
        ),
    )
    variants: list[SAMLLMClientSpecConfigExperimentVariant] = Field(
        ...,
        min_length=1,
        description=(
            f"{class_identifier}.variants[list]. Required. The variants that the control is compared with. Side by "
            "side, each sampled message compares the control with one of them, chosen at random."
        ),
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        """
        Check the experiment's name.

        :raises ValueError: If it isn't a name.
        """
        return check_name(value, "experiment.name")

    @model_validator(mode="after")
    def validate_variants(self) -> "SAMLLMClientSpecConfigExperiment":
        """
        Check the variants' names, and their weights for the mode.

        :raises ValueError: If two variants have the same name, a split variant has no weight, the weights leave the
            control nothing, or a side-by-side experiment gives weights or a split one gives sideBySide.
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
        Return the control's share of new chat sessions in a split experiment, in percent.

        :returns: 100 minus the variants' weights.
        """
        total = 0
        for variant in self.variants:
            total += variant.weight or 0
        weight = TOTAL_WEIGHT - total
        return weight

    def side_by_side_percent(self) -> int:
        """
        Return the share of a person's messages, in percent, that get two answers side by side.

        :returns: ``sideBySide.percent``, or its default.
        """
        if self.sideBySide is None:
            return DEFAULT_SIDE_BY_SIDE_PERCENT
        return self.sideBySide.percent

    def variant_named(self, name: str) -> Optional[SAMLLMClientSpecConfigExperimentVariant]:
        """
        Return the variant of a name.

        :param name: The variant's name.
        :returns: The variant, or None for the control, or a name that the experiment no longer has.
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
