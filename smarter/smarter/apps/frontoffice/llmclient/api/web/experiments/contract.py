"""
The contract of the A/B test report of an LLMClient: the JSON of its API, as Pydantic models.

The A/B test tab of the web console's LLMClient list displays the report (:class:`ExperimentReport`): the figures of
each variant and of the control, whether the difference is significant, the winner, if there is one, and the change to
the manifest that would make the winner's settings the LLMClient's own. The figures of a split test are its sessions,
and their likes, dislikes and votes of no opinion. Those of a side-by-side test are its pairs of answers, and which
answers people preferred.

:mod:`smarter.apps.frontoffice.llmclient.api.web.experiments.views` builds every JSON response from these models, in
camelCase. The CSV of the sessions or pairs is a file, so it has no model here: see
:func:`smarter.apps.frontoffice.llmclient.reports.experiment.experiment_csv`.

``manage.py export_experiment_report_schema`` writes the JSON Schema of the models to ``experiment-report.schema.json``,
beside this module. The web console generates its TypeScript types from it (``make experiment-report-contract``). A test
fails if the committed schema is out of date.
"""

from datetime import date
from pathlib import Path
from typing import Literal, Optional

from pydantic import Field, JsonValue
from pydantic.json_schema import models_json_schema

from smarter.lib import json
from smarter.lib.json_schema import smarter_schema_id
from smarter.lib.reports.contract import UsageReportModel
from smarter.lib.typing import SmarterDictType

SCHEMA_PATH = Path(__file__).parent / "experiment-report.schema.json"
"""The path of the committed JSON Schema of the contract."""
SCHEMA_ID = smarter_schema_id("experiment-report.schema.json")
"""The ``$id`` of the JSON Schema."""

ExperimentReportMode = Literal["split", "sideBySide"]
"""How the experiment compares its variants with the control: the manifest's ``spec.config.experiment.mode``."""

ExperimentVerdict = Literal["control", "better", "worse", "no_difference", "too_few"]
"""
The result of the comparison of a variant with the control.

- ``control``: the row is the control's own.
- ``better`` and ``worse``: the difference is significant.
- ``no_difference``: the difference may be due to chance.
- ``too_few``: there are too few votes or answered pairs for a verdict.
"""


###############################################################################
# The query
###############################################################################
class ExperimentReportQuery(UsageReportModel):
    """The query string of the report and the CSV: the experiment, and the range of days."""

    experiment: Optional[str] = Field(
        default=None, description="The experiment's name, or none for the LLMClient's current one."
    )
    start: Optional[date] = Field(
        default=None, description="The first day of the sessions or pairs, or none for the first."
    )
    end: Optional[date] = Field(default=None, description="The last day, or none for today.")


###############################################################################
# The report
###############################################################################
class ExperimentVariantRow(UsageReportModel):
    """One variant's figures, or the control's, and how they compare with the control's."""

    variant: str = Field(..., description="'a', the control, or the variant's name.")
    weight: Optional[int] = Field(default=None, description="A split test's share of new sessions, in percent.")
    changes: dict[str, JsonValue] = Field(
        default_factory=dict,
        description="The prompt settings that the variant changes, as the manifest names them. Empty for the control, "
        "and for an experiment that the LLMClient no longer runs.",
    )
    sessions: int = Field(default=0, description="A split test's sessions that the variant answered.")
    likes: int = Field(default=0, description="The likes of the answers in those sessions.")
    dislikes: int = Field(default=0, description="Their dislikes.")
    neutrals: int = Field(default=0, description="Their votes of no opinion either way.")
    like_rate: Optional[float] = Field(
        default=None, description="likes / (likes + dislikes + neutrals), or null without votes."
    )
    score: Optional[float] = Field(
        default=None,
        description="(likes - dislikes) / (likes + dislikes + neutrals), from -1 to 1, or null without votes. A "
        "vote of no opinion counts 0.",
    )
    pairs: int = Field(default=0, description="A side-by-side test's pairs that showed the variant's answer.")
    preferred: int = Field(default=0, description="The pairs whose pick was the variant's answer alone.")
    control_preferred: int = Field(default=0, description="The pairs whose pick was the control's answer alone.")
    both: int = Field(default=0, description="The pairs whose pick was both answers.")
    neither: int = Field(default=0, description="The pairs whose pick was neither.")
    no_opinion: int = Field(default=0, description="The pairs that the person had no opinion about.")
    waiting: int = Field(default=0, description="The pairs that wait for a pick.")
    p_value: Optional[float] = Field(
        default=None,
        description="How likely a difference from the control at least this large is by chance. Null for the control.",
    )
    verdict: ExperimentVerdict


class ExperimentReport(UsageReportModel):
    """What an LLMClient's A/B test adds up to, over a range of days."""

    llmclient_id: int
    experiment: Optional[str] = Field(
        default=None, description="The experiment's name, or null for an LLMClient that never ran one."
    )
    mode: Optional[ExperimentReportMode] = None
    running: bool = Field(default=False, description="Whether it is the LLMClient's current experiment.")
    experiments: list[str] = Field(
        default_factory=list,
        description="Every experiment of the LLMClient that has sessions or pairs, and its current one, by name.",
    )
    start: Optional[date] = None
    end: Optional[date] = None
    variants: list[ExperimentVariantRow] = Field(
        default_factory=list, description="The control first, then each variant."
    )
    winner: Optional[str] = Field(
        default=None,
        description="The variant that did significantly better than the control, the best of them if several did, or "
        "null.",
    )
    promotion: Optional[str] = Field(
        default=None,
        description="The YAML of the manifest's spec.config.prompt settings that would make the winner the "
        "LLMClient's own. Smarter never applies it.",
    )
    significance_level: float = Field(..., description="The p-value below which a difference is significant.")
    minimum: int = Field(
        ...,
        description="The fewest votes per variant (split), or answered pairs, ties included (side by side), before a "
        "verdict.",
    )


RESPONSE_MODELS: tuple[type[UsageReportModel], ...] = (ExperimentReport,)
"""The models of the API's responses, whose serialization the schema describes."""

REQUEST_MODELS: tuple[type[UsageReportModel], ...] = (ExperimentReportQuery,)
"""The models of the API's requests, whose validation the schema describes."""


def contract_schema() -> SmarterDictType:
    """
    Return the JSON Schema of the contract (draft 2020-12), with one definition per model, in ``$defs``.

    :returns: The schema.
    """
    models = [(model, "serialization") for model in RESPONSE_MODELS]
    models += [(model, "validation") for model in REQUEST_MODELS]
    _, schema = models_json_schema(
        models,  # type: ignore[arg-type]
        title="Smarter A/B test report api contract",
        description=(
            "The request and response of an LLMClient's A/B test report. "
            "Generated from smarter.apps.frontoffice.llmclient.api.web.experiments.contract; do not edit."
        ),
    )
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": SCHEMA_ID, **schema}


def contract_schema_json() -> str:
    """
    Return the JSON Schema of the contract as the text of ``experiment-report.schema.json``.

    :returns: The indented JSON, with sorted keys and a final newline.
    """
    return json.dumps(contract_schema(), indent=2, sort_keys=True) + "\n"


__all__ = [
    "REQUEST_MODELS",
    "RESPONSE_MODELS",
    "SCHEMA_ID",
    "SCHEMA_PATH",
    "ExperimentReport",
    "ExperimentReportMode",
    "ExperimentReportQuery",
    "ExperimentVariantRow",
    "ExperimentVerdict",
    "contract_schema",
    "contract_schema_json",
]
