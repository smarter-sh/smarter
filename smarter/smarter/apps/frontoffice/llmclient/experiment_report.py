"""
The report of an LLMClient's A/B test: how each variant compares with the control, and the CSV behind it.

The web console's A/B test report api, :mod:`smarter.apps.frontoffice.llmclient.api.web.experiments.views`, answers from these
functions. :mod:`smarter.apps.backoffice.prompt.experiments` describes the experiments themselves.

**Split tests** are judged by the votes on the answers in each variant's sessions
(:class:`~smarter.apps.backoffice.prompt.models.Feedback`): likes, dislikes, and votes of no opinion, each of which weighs as much
as the others. A variant's votes are compared with the control's by a Mann-Whitney U test, which ranks a dislike below
no opinion, and no opinion below a like, once each has at least :data:`MINIMUM_VOTES` votes. The row's ``score``, the
likes less the dislikes over all the votes, says which way a difference goes.

**Side-by-side tests** are judged by the person's picks between the control's answer and a variant's
(:class:`~smarter.apps.backoffice.prompt.models.ContentChoice`). A pick of one answer alone prefers it; both, neither and no
opinion are ties, which count as half a pick for each answer, and a pair that waits counts for nothing. The picks are
compared by a sign test with ties, once there are at least :data:`MINIMUM_DECISIVE_PICKS` of them, ties included.

A difference is significant below :data:`~smarter.lib.significance.SIGNIFICANCE_LEVEL`. The winner is the variant that
did significantly better than the control, the most significant one if several did. Smarter never promotes it: the
report shows the change to the manifest that would.

**Who sees the report.** Anyone who may read the LLMClient, as for its usage reports. The report holds counts, and the
CSV the ids of sessions and pairs, never what anyone wrote.
"""

import csv
import io
from collections import Counter
from datetime import date, datetime, time, timedelta
from typing import Optional

from django.db.models import Count, QuerySet
from django.utils import timezone

from smarter.apps.backoffice.prompt.content_choices import VARIANT_KEY
from smarter.apps.backoffice.prompt.models import (
    ContentChoice,
    ExperimentAssignment,
    Feedback,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.frontoffice.llmclient.api.web.experiments.contract import (
    ExperimentReport,
    ExperimentReportMode,
    ExperimentReportQuery,
    ExperimentVariantRow,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.experiment import (
    CONTROL_VARIANT,
    SIDE_BY_SIDE,
    SPLIT,
    SAMLLMClientSpecConfigExperiment,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.reports.usage import LLMCLIENT_REPORTS
from smarter.lib.manifest.parsing import manifest_to_yaml
from smarter.lib.significance import (
    SIGNIFICANCE_LEVEL,
    mann_whitney_p_value,
    sign_test_with_ties_p_value,
)

MINIMUM_VOTES = 100
"""The fewest votes, of any kind, that the control and a variant each need in a split test before they are compared."""

MINIMUM_DECISIVE_PICKS = 30
"""The fewest answered pairs, ties included, that a variant needs in a side-by-side test before it is compared."""

PICK_VARIANT = "variant"
PICK_CONTROL = "control"
PICK_BOTH = "both"
PICK_NEITHER = "neither"
PICK_NO_OPINION = "no_opinion"
PICK_WAITING = "waiting"
"""The picks of a side-by-side pair, as the CSV names them."""


###############################################################################
# The LLMClient and its experiments
###############################################################################
def report_llmclient(user_profile: UserProfile, llmclient_id: int) -> Optional[LLMClient]:
    """
    Return an LLMClient that a user may report on: one that they may read, as for its usage reports.

    :param user_profile: The user's profile.
    :param llmclient_id: The LLMClient's id.
    :returns: The LLMClient, or None if there is none, or the user may not read it.
    """
    readable = LLMCLIENT_REPORTS.readable(user_profile)
    llmclient: Optional[LLMClient] = readable.filter(pk=llmclient_id).first()
    return llmclient


def experiment_names(llmclient: LLMClient) -> list[str]:
    """
    Return the names of an LLMClient's experiments: its current one first, then the others that have data, by name.

    :param llmclient: The LLMClient.
    :returns: The names.
    """
    assigned = ExperimentAssignment.objects.filter(prompt__llmclient=llmclient).values_list("experiment", flat=True)
    paired = ContentChoice.objects.filter(prompt__llmclient=llmclient).exclude(experiment="")
    paired_names = paired.values_list("experiment", flat=True)
    past = set(assigned.distinct()) | set(paired_names.distinct())
    names = []
    current = llmclient.experiment_settings()
    if current is not None:
        names.append(current.name)
        past.discard(current.name)
    names.extend(sorted(past))
    return names


def in_days(rows: QuerySet, start: Optional[date], end: Optional[date]) -> QuerySet:
    """
    Return the rows that were created in a range of days.

    :param rows: The rows, of a model with ``created_at``.
    :param start: The first day, or None for no limit.
    :param end: The last day, or None for no limit.
    :returns: The rows created on or after the first day, and before the end of the last.
    """
    current_timezone = timezone.get_current_timezone()
    if start is not None:
        first_moment = datetime.combine(start, time.min, tzinfo=current_timezone)
        rows = rows.filter(created_at__gte=first_moment)
    if end is not None:
        next_day = end + timedelta(days=1)
        end_moment = datetime.combine(next_day, time.min, tzinfo=current_timezone)
        rows = rows.filter(created_at__lt=end_moment)
    return rows


def assignments_of(llmclient: LLMClient, name: str, query: ExperimentReportQuery) -> QuerySet:
    """
    Return the sessions of a split test, in the query's range of days.

    :param llmclient: The LLMClient.
    :param name: The experiment's name.
    :param query: The query.
    :returns: The sessions' assignments, oldest first.
    """
    rows = ExperimentAssignment.objects.filter(prompt__llmclient=llmclient, experiment=name)
    rows = in_days(rows, query.start, query.end)
    return rows.order_by("id")


def pairs_of(llmclient: LLMClient, name: str, query: ExperimentReportQuery) -> QuerySet:
    """
    Return the pairs of a side-by-side test, in the query's range of days.

    :param llmclient: The LLMClient.
    :param name: The experiment's name.
    :param query: The query.
    :returns: The pairs, with their picks, oldest first.
    """
    rows = ContentChoice.objects.filter(prompt__llmclient=llmclient, experiment=name).select_related("answer")
    rows = in_days(rows, query.start, query.end)
    return rows.order_by("id")


def mode_of(
    llmclient: LLMClient, name: str, settings: Optional[SAMLLMClientSpecConfigExperiment]
) -> ExperimentReportMode:
    """
    Return an experiment's mode: the manifest's, or, for an experiment that the LLMClient no longer runs, the mode.

    that its data shows.

    :param llmclient: The LLMClient.
    :param name: The experiment's name.
    :param settings: The experiment's settings, if it is the LLMClient's current one.
    :returns: ``split`` or ``sideBySide``.
    """
    if settings is not None:
        mode: ExperimentReportMode = settings.mode
        return mode
    has_pairs = ContentChoice.objects.filter(prompt__llmclient=llmclient, experiment=name).exists()
    if has_pairs:
        return SIDE_BY_SIDE
    return SPLIT


###############################################################################
# Split tests
###############################################################################
def votes_by_session(prompt_ids: list[int]) -> dict[int, Counter]:
    """
    Return the votes on each session's answers: its likes, dislikes and votes of no opinion.

    :param prompt_ids: The sessions' ids.
    :returns: Each session's counts, by vote, by the session's id.
    """
    counts: dict[int, Counter] = {}
    rows = Feedback.objects.filter(prompt_id__in=prompt_ids).values("prompt_id", "vote").annotate(total=Count("id"))
    for row in rows:
        session_counts = counts.setdefault(row["prompt_id"], Counter())
        session_counts[row["vote"]] += row["total"]
    return counts


def votes_of(row: ExperimentVariantRow) -> int:
    """
    Return a split test's row's votes, of every kind.

    :param row: The row.
    :returns: Its likes, dislikes and votes of no opinion.
    """
    votes = row.likes + row.dislikes + row.neutrals
    return votes


def split_verdict(control: ExperimentVariantRow, row: ExperimentVariantRow) -> None:
    """
    Compare a split test's variant with the control by their votes, and set the variant's p-value and verdict.

    :param control: The control's row.
    :param row: The variant's row, which is changed.
    """
    if votes_of(control) < MINIMUM_VOTES or votes_of(row) < MINIMUM_VOTES:
        row.verdict = "too_few"
        return
    # each group's votes, counted from the lowest to the highest: dislikes, then no opinion, then likes.
    control_counts = (control.dislikes, control.neutrals, control.likes)
    counts = (row.dislikes, row.neutrals, row.likes)
    row.p_value = mann_whitney_p_value(control_counts, counts)
    if row.p_value >= SIGNIFICANCE_LEVEL:
        row.verdict = "no_difference"
    elif (row.score or 0) > (control.score or 0):
        row.verdict = "better"
    else:
        row.verdict = "worse"


def split_rows(
    llmclient: LLMClient, name: str, settings: Optional[SAMLLMClientSpecConfigExperiment], query: ExperimentReportQuery
) -> list[ExperimentVariantRow]:
    """
    Return each variant's figures in a split test, the control's first.

    :param llmclient: The LLMClient.
    :param name: The experiment's name.
    :param settings: The experiment's settings, if it is the LLMClient's current one.
    :param query: The query.
    :returns: The rows.
    """
    rows = variant_rows(settings)
    assignments = list(assignments_of(llmclient, name, query).values_list("prompt_id", "variant"))
    votes = votes_by_session([prompt_id for prompt_id, _ in assignments])
    for prompt_id, variant in assignments:
        row = row_named(rows, variant)
        row.sessions += 1
        session_votes = votes.get(prompt_id, Counter())
        row.likes += session_votes[Feedback.Votes.LIKE.value]
        row.dislikes += session_votes[Feedback.Votes.DISLIKE.value]
        row.neutrals += session_votes[Feedback.Votes.NEUTRAL.value]
    for row in rows.values():
        votes_cast = votes_of(row)
        if votes_cast:
            row.like_rate = row.likes / votes_cast
            row.score = (row.likes - row.dislikes) / votes_cast
    control = rows[CONTROL_VARIANT]
    for row in rows.values():
        if row.variant != CONTROL_VARIANT:
            split_verdict(control, row)
    return list(rows.values())


###############################################################################
# Side-by-side tests
###############################################################################
def pick_of(choice: ContentChoice) -> tuple[str, str, int]:
    """
    Return the variant of a side-by-side pair, what the person picked, and where the variant's answer was shown.

    :param choice: The pair, with its pick.
    :returns: The variant's name, the pick (see :data:`PICK_VARIANT` and its siblings), and the variant's answer's
        number, 1 or 2.
    """
    variant = CONTROL_VARIANT
    position = 0
    for number, option in enumerate(choice.options, start=1):
        name = option.get(VARIANT_KEY, CONTROL_VARIANT)
        if name != CONTROL_VARIANT:
            variant = name
            position = number
    answer = getattr(choice, "answer", None)
    if answer is None:
        return variant, PICK_WAITING, position
    if answer.no_opinion:
        return variant, PICK_NO_OPINION, position
    picks = answer.picks
    if len(picks) == 2:
        return variant, PICK_BOTH, position
    if not picks:
        return variant, PICK_NEITHER, position
    if picks[0] == position:
        return variant, PICK_VARIANT, position
    return variant, PICK_CONTROL, position


def side_by_side_verdict(row: ExperimentVariantRow) -> None:
    """
    Compare a side-by-side test's variant with the control by its picks, and set its p-value and verdict.

    Both, neither and no opinion are ties: they weigh as much as a pick of one answer, and make a difference harder to
    call.

    :param row: The variant's row, which is changed.
    """
    ties = row.both + row.neither + row.no_opinion
    answered = row.preferred + row.control_preferred + ties
    if answered < MINIMUM_DECISIVE_PICKS:
        row.verdict = "too_few"
        return
    row.p_value = sign_test_with_ties_p_value(row.preferred, row.control_preferred, ties)
    if row.p_value >= SIGNIFICANCE_LEVEL:
        row.verdict = "no_difference"
    elif row.preferred > row.control_preferred:
        row.verdict = "better"
    else:
        row.verdict = "worse"


def side_by_side_rows(
    llmclient: LLMClient, name: str, settings: Optional[SAMLLMClientSpecConfigExperiment], query: ExperimentReportQuery
) -> list[ExperimentVariantRow]:
    """
    Return each variant's figures in a side-by-side test, the control's first.

    The control's row adds up every pair: its ``preferred`` is the pairs whose pick was the control's answer alone.

    :param llmclient: The LLMClient.
    :param name: The experiment's name.
    :param settings: The experiment's settings, if it is the LLMClient's current one.
    :param query: The query.
    :returns: The rows.
    """
    rows = variant_rows(settings)
    control = rows[CONTROL_VARIANT]
    for choice in pairs_of(llmclient, name, query):
        variant, pick, _ = pick_of(choice)
        row = row_named(rows, variant)
        row.pairs += 1
        control.pairs += 1
        if pick == PICK_VARIANT:
            row.preferred += 1
        elif pick == PICK_CONTROL:
            row.control_preferred += 1
            control.preferred += 1
        elif pick == PICK_BOTH:
            row.both += 1
            control.both += 1
        elif pick == PICK_NEITHER:
            row.neither += 1
            control.neither += 1
        elif pick == PICK_NO_OPINION:
            row.no_opinion += 1
            control.no_opinion += 1
        else:
            row.waiting += 1
            control.waiting += 1
    for row in rows.values():
        if row.variant != CONTROL_VARIANT:
            side_by_side_verdict(row)
    return list(rows.values())


###############################################################################
# The report
###############################################################################
def variant_rows(settings: Optional[SAMLLMClientSpecConfigExperiment]) -> dict[str, ExperimentVariantRow]:
    """
    Return an empty row for the control and for each of the experiment's variants, in the manifest's order.

    :param settings: The experiment's settings, or None for an experiment that the LLMClient no longer runs, whose
        variants are those that its data names.
    :returns: The rows, by variant.
    """
    control_weight = None
    if settings is not None and settings.mode == SPLIT:
        control_weight = settings.control_weight()
    rows = {CONTROL_VARIANT: ExperimentVariantRow(variant=CONTROL_VARIANT, weight=control_weight, verdict="control")}
    if settings is None:
        return rows
    for variant in settings.variants:
        changes = variant.prompt.model_dump(mode="json", exclude_none=True)
        row = ExperimentVariantRow(variant=variant.name, weight=variant.weight, changes=changes, verdict="too_few")
        rows[variant.name] = row
    return rows


def row_named(rows: dict[str, ExperimentVariantRow], variant: str) -> ExperimentVariantRow:
    """
    Return a variant's row, adding one for a variant that the experiment no longer has.

    :param rows: The rows, by variant.
    :param variant: The variant's name.
    :returns: Its row.
    """
    row = rows.get(variant)
    if row is None:
        row = ExperimentVariantRow(variant=variant, verdict="too_few")
        rows[variant] = row
    return row


def winner_of(rows: list[ExperimentVariantRow]) -> Optional[ExperimentVariantRow]:
    """
    Return the variant that did significantly better than the control, the most significant if several did.

    :param rows: The rows.
    :returns: The winner's row, or None.
    """
    winner: Optional[ExperimentVariantRow] = None
    for row in rows:
        if row.verdict != "better" or row.p_value is None:
            continue
        if winner is None or winner.p_value is None or row.p_value < winner.p_value:
            winner = row
    return winner


def promotion_of(winner: Optional[ExperimentVariantRow]) -> Optional[str]:
    """
    Return the manifest's settings that would make a winner's changes the LLMClient's own.

    :param winner: The winner's row.
    :returns: The YAML of ``spec.config.prompt`` with the winner's changes, or None without a winner, or for a winner
        whose changes are no longer known.
    """
    if winner is None or not winner.changes:
        return None
    manifest = {"spec": {"config": {"prompt": winner.changes}}}
    text = manifest_to_yaml(manifest)
    return text


def chosen_experiment(query: ExperimentReportQuery, names: list[str]) -> Optional[str]:
    """
    Return the experiment that the query asks about: the one it names, or else the LLMClient's current one, or else the.

    first of the others by name.

    :param query: The query.
    :param names: The LLMClient's experiments, from :func:`experiment_names`.
    :returns: The experiment's name, or None for an LLMClient that never ran one.
    """
    if query.experiment:
        return query.experiment
    if names:
        return names[0]
    return None


def build_report(llmclient: LLMClient, query: ExperimentReportQuery) -> ExperimentReport:
    """
    Return the report of one of an LLMClient's experiments.

    :param llmclient: The LLMClient.
    :param query: The query: the experiment, and the range of days.
    :returns: The report.
    """
    names = experiment_names(llmclient)
    name = chosen_experiment(query, names)
    report = ExperimentReport(
        llmclient_id=llmclient.pk,
        experiments=names,
        start=query.start,
        end=query.end,
        significance_level=SIGNIFICANCE_LEVEL,
        minimum=MINIMUM_VOTES,
    )
    if name is None:
        return report
    current = llmclient.experiment_settings()
    settings = current if current is not None and current.name == name else None
    mode = mode_of(llmclient, name, settings)
    if mode == SPLIT:
        rows = split_rows(llmclient, name, settings, query)
    else:
        rows = side_by_side_rows(llmclient, name, settings, query)
        report.minimum = MINIMUM_DECISIVE_PICKS
    winner = winner_of(rows)
    report.experiment = name
    report.mode = mode
    report.running = settings is not None
    report.variants = rows
    report.winner = winner.variant if winner is not None else None
    report.promotion = promotion_of(winner)
    return report


###############################################################################
# The CSV
###############################################################################
def experiment_csv(llmclient: LLMClient, query: ExperimentReportQuery) -> str:
    """
    Return the CSV of an experiment, oldest first: a row per session of a split test, or per pair of a side by side.

    A split test's columns are ``created``, ``session``, ``variant``, ``likes``, ``dislikes`` and ``neutrals`` (votes of
    no opinion). A side-by-side test's are ``created``, ``session``, ``pair``, ``variant``, ``variant_shown`` (1 or 2,
    where its answer was) and ``pick`` (variant, control, both, neither, no_opinion or waiting). No answer, and nothing
    that anyone wrote, is in it.

    :param llmclient: The LLMClient.
    :param query: The query: the experiment, and the range of days.
    :returns: The CSV, with a header row. Just the header for an LLMClient that never ran an experiment.
    """
    names = experiment_names(llmclient)
    name = chosen_experiment(query, names)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    current = llmclient.experiment_settings()
    settings = current if current is not None and name is not None and current.name == name else None
    mode: ExperimentReportMode = SPLIT
    if name is not None:
        mode = mode_of(llmclient, name, settings)
    if mode == SPLIT:
        writer.writerow(["created", "session", "variant", "likes", "dislikes", "neutrals"])
        if name is None:
            return buffer.getvalue()
        assignments = list(assignments_of(llmclient, name, query))
        votes = votes_by_session([assignment.prompt_id for assignment in assignments])  # type: ignore[attr-defined]
        for assignment in assignments:
            session_votes = votes.get(assignment.prompt_id, Counter())  # type: ignore[attr-defined]
            likes = session_votes[Feedback.Votes.LIKE.value]
            dislikes = session_votes[Feedback.Votes.DISLIKE.value]
            neutrals = session_votes[Feedback.Votes.NEUTRAL.value]
            created = assignment.created_at.isoformat()
            session_id = assignment.prompt_id  # type: ignore[attr-defined]
            writer.writerow([created, session_id, assignment.variant, likes, dislikes, neutrals])
        return buffer.getvalue()
    writer.writerow(["created", "session", "pair", "variant", "variant_shown", "pick"])
    for choice in pairs_of(llmclient, name or "", query):
        variant, pick, position = pick_of(choice)
        created = choice.created_at.isoformat()
        writer.writerow([created, choice.prompt_id, choice.pk, variant, position, pick])  # type: ignore[attr-defined]
    return buffer.getvalue()


def csv_filename(llmclient: LLMClient, experiment: Optional[str], today: Optional[date] = None) -> str:
    """
    Return the name of an experiment's CSV file.

    :param llmclient: The LLMClient.
    :param experiment: The experiment's name, or None.
    :param today: The day to name, or None for today.
    :returns: e.g. ``stackademy-brevity-2026-12-20.csv``.
    """
    day = today or timezone.localdate()
    name = experiment or "experiment"
    filename = f"{llmclient.name}-{name}-{day.isoformat()}.csv"
    return filename


__all__ = [
    "MINIMUM_DECISIVE_PICKS",
    "MINIMUM_VOTES",
    "build_report",
    "chosen_experiment",
    "csv_filename",
    "experiment_csv",
    "experiment_names",
    "report_llmclient",
]
