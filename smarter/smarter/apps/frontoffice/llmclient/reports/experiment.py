"""
The report on an LLMClient's A/B test: how each variant compares with the control, and the data behind it as CSV.

An author runs an experiment to learn whether a change to the prompt settings makes the answers better. The report says
whether the difference between a variant and the control is statistically significant. The web console's api,
:mod:`smarter.apps.frontoffice.llmclient.api.web.experiments.views`, calls :func:`build_report` and
:func:`experiment_csv`. :mod:`smarter.apps.backoffice.prompt.experiments` describes the experiments themselves.

**Split tests** compare the votes on the answers in each variant's sessions
(:class:`~smarter.apps.backoffice.prompt.models.Feedback`): likes, dislikes and votes of no opinion. A Mann-Whitney U
test compares the votes of a variant with those of the control, once each has at least :data:`MINIMUM_VOTES`. It ranks a
dislike below no opinion, and no opinion below a like. The ``score`` of a row, which is the likes minus the dislikes,
divided by all votes, shows the direction of a difference.

**Side-by-side tests** compare what people chose when they saw the control's answer next to a variant's
(:class:`~smarter.apps.backoffice.prompt.models.ContentChoice`). A choice of one answer alone is a preference. Both,
neither and no opinion are ties, and a pair without a choice is not counted. A sign test with ties compares the choices,
once there are at least :data:`MINIMUM_DECISIVE_PICKS`, ties included.

**The winner** is the variant that did better than the control with a p-value below
:data:`~smarter.lib.significance.SIGNIFICANCE_LEVEL`. If several did, it is the one with the lowest p-value. Smarter
never applies the winner's settings by itself: the report shows the change to the manifest that would.

**Access.** Whoever may read the LLMClient may see the report. It contains counts, and the CSV contains the ids of
sessions and pairs. Neither contains what anyone wrote.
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
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.experiment import (
    CONTROL_VARIANT,
    SIDE_BY_SIDE,
    SPLIT,
    SAMLLMClientSpecConfigExperiment,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.manifest.parsing import manifest_to_yaml
from smarter.lib.significance import (
    SIGNIFICANCE_LEVEL,
    mann_whitney_p_value,
    sign_test_with_ties_p_value,
)

from .usage import LLMCLIENT_REPORTS

MINIMUM_VOTES = 100
"""The number of votes that the control and a variant must each have in a split test before they are compared."""

MINIMUM_DECISIVE_PICKS = 30
"""The number of answered pairs, ties included, that a variant needs in a side-by-side test before it is compared."""

PICK_VARIANT = "variant"
"""The person preferred the variant's answer.

The ``PICK_`` constants are the values of the CSV's ``pick`` column.
"""

PICK_CONTROL = "control"
"""The person preferred the control's answer."""

PICK_BOTH = "both"
"""The person chose both answers, which counts as a tie."""

PICK_NEITHER = "neither"
"""The person chose neither answer, which counts as a tie."""

PICK_NO_OPINION = "no_opinion"
"""The person had no opinion, which counts as a tie."""

PICK_WAITING = "waiting"
"""The person has not chosen yet, so the pair is not part of the comparison."""


###############################################################################
# The LLMClient and its experiments
###############################################################################
def report_llmclient(user_profile: UserProfile, llmclient_id: int) -> Optional[LLMClient]:
    """
    Return an LLMClient if a user may see its reports, which is the case if they may read the LLMClient.

    :param user_profile: The user's profile.
    :param llmclient_id: The LLMClient's id.
    :returns: The LLMClient, or None if it does not exist or the user may not read it.
    """
    readable = LLMCLIENT_REPORTS.readable(user_profile)
    llmclient: Optional[LLMClient] = readable.filter(pk=llmclient_id).first()
    return llmclient


def experiment_names(llmclient: LLMClient) -> list[str]:
    """
    Return the names of an LLMClient's experiments: the current one first, then the past ones that have data, by name.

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
    Restrict rows to those that were created in a range of days, in the current time zone.

    :param rows: The rows of a model that has a ``created_at`` field.
    :param start: The first day, or None for no lower limit.
    :param end: The last day, which is included, or None for no upper limit.
    :returns: The rows created in the range.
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
    Return the sessions that took part in a split test, with the variant of each, in the query's range of days.

    :param llmclient: The LLMClient.
    :param name: The experiment's name.
    :param query: The query, whose range of days is used.
    :returns: The :class:`~smarter.apps.backoffice.prompt.models.ExperimentAssignment` rows, oldest first.
    """
    rows = ExperimentAssignment.objects.filter(prompt__llmclient=llmclient, experiment=name)
    rows = in_days(rows, query.start, query.end)
    return rows.order_by("id")


def pairs_of(llmclient: LLMClient, name: str, query: ExperimentReportQuery) -> QuerySet:
    """
    Return the pairs of answers that a side-by-side test showed, in the query's range of days.

    :param llmclient: The LLMClient.
    :param name: The experiment's name.
    :param query: The query, whose range of days is used.
    :returns: The :class:`~smarter.apps.backoffice.prompt.models.ContentChoice` rows, oldest first, with their picks.
    """
    rows = ContentChoice.objects.filter(prompt__llmclient=llmclient, experiment=name).select_related("answer")
    rows = in_days(rows, query.start, query.end)
    return rows.order_by("id")


def mode_of(
    llmclient: LLMClient, name: str, settings: Optional[SAMLLMClientSpecConfigExperiment]
) -> ExperimentReportMode:
    """
    Return whether an experiment is a split test or a side-by-side test.

    The manifest determines the mode of the current experiment. The mode of a past one is inferred from its data: only a
    side-by-side test has pairs of answers.

    :param llmclient: The LLMClient.
    :param name: The experiment's name.
    :param settings: The experiment's settings, or None if it is not the LLMClient's current one.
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
    Count the votes on the answers in each session, by kind of vote.

    :param prompt_ids: The ids of the sessions.
    :returns: The counts of each session, keyed by its id. A session without votes is absent.
    """
    counts: dict[int, Counter] = {}
    rows = Feedback.objects.filter(prompt_id__in=prompt_ids).values("prompt_id", "vote").annotate(total=Count("id"))
    for row in rows:
        session_counts = counts.setdefault(row["prompt_id"], Counter())
        session_counts[row["vote"]] += row["total"]
    return counts


def votes_of(row: ExperimentVariantRow) -> int:
    """
    Return the total number of votes of a variant in a split test: likes, dislikes and votes of no opinion.

    :param row: The variant's row.
    :returns: The number of votes.
    """
    votes = row.likes + row.dislikes + row.neutrals
    return votes


def split_verdict(control: ExperimentVariantRow, row: ExperimentVariantRow) -> None:
    """
    Compare a variant of a split test with the control, and set the ``p_value`` and ``verdict`` of its row.

    If either has fewer than :data:`MINIMUM_VOTES` votes, the verdict is ``too_few``, and there is no p-value.

    :param control: The control's row.
    :param row: The variant's row, which is modified.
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
    Return the results of a split test: one row for the control, followed by one for each variant.

    :param llmclient: The LLMClient.
    :param name: The experiment's name.
    :param settings: The experiment's settings, or None if it is not the LLMClient's current one.
    :param query: The query, whose range of days is used.
    :returns: The rows, with their counts, rates and verdicts.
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
    Return the variant of a pair of answers, what the person chose, and the position of the variant's answer.

    :param choice: The pair, with its pick.
    :returns: Three values: the variant's name, one of the ``PICK_`` constants, and the position at which the variant's
        answer was shown, 1 or 2. The position is 0 if neither answer is a variant's.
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
    Compare a variant of a side-by-side test with the control, and set the ``p_value`` and ``verdict`` of its row.

    Both, neither and no opinion are ties. They count towards the minimum of :data:`MINIMUM_DECISIVE_PICKS`, below which
    the verdict is ``too_few``, and they make a significant difference less likely.

    :param row: The variant's row, which is modified.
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
    Return the results of a side-by-side test: one row for the control, followed by one for each variant.

    The control's row contains the totals of all pairs. Its ``preferred`` is the number of pairs in which the person
    chose the control's answer alone.

    :param llmclient: The LLMClient.
    :param name: The experiment's name.
    :param settings: The experiment's settings, or None if it is not the LLMClient's current one.
    :param query: The query, whose range of days is used.
    :returns: The rows, with their counts and verdicts.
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
    Return a row without counts for the control and for each variant, in the order of the manifest.

    :param settings: The experiment's settings, or None for a past experiment. Its variants are not known in advance, so
        only the control has a row, and :func:`row_named` adds the others as they occur in the data.
    :returns: The rows, keyed by variant.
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
    Return the row of a variant, and add one for a variant that the experiment's settings no longer contain.

    :param rows: The rows, keyed by variant, which may be modified.
    :param variant: The variant's name.
    :returns: The variant's row.
    """
    row = rows.get(variant)
    if row is None:
        row = ExperimentVariantRow(variant=variant, verdict="too_few")
        rows[variant] = row
    return row


def winner_of(rows: list[ExperimentVariantRow]) -> Optional[ExperimentVariantRow]:
    """
    Return the variant that did significantly better than the control.

    If several did, it is the one with the lowest p-value.

    :param rows: The rows of the experiment.
    :returns: The winner's row, or None if no variant did significantly better.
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
    Return the manifest settings that would make the winner's changes permanent.

    :param winner: The winner's row, or None.
    :returns: YAML with the changes under ``spec.config.prompt``, or None if there is no winner, or if its changes are
        not known, as for a past experiment.
    """
    if winner is None or not winner.changes:
        return None
    manifest = {"spec": {"config": {"prompt": winner.changes}}}
    text = manifest_to_yaml(manifest)
    return text


def chosen_experiment(query: ExperimentReportQuery, names: list[str]) -> Optional[str]:
    """
    Return the name of the experiment to report on.

    :param query: The query, which may name an experiment.
    :param names: The names of the LLMClient's experiments, from :func:`experiment_names`.
    :returns: The query's experiment, or else the first of the names, which is the current experiment if there is one.
        None if the LLMClient has never had an experiment.
    """
    if query.experiment:
        return query.experiment
    if names:
        return names[0]
    return None


def build_report(llmclient: LLMClient, query: ExperimentReportQuery) -> ExperimentReport:
    """
    Build the report of one of an LLMClient's experiments.

    :param llmclient: The LLMClient.
    :param query: The query: the experiment and the range of days.
    :returns: The report. It contains no variants if the LLMClient has never had an experiment.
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
    Return the data of an experiment as CSV: one row for each session of a split test, or for each pair of answers.

    The rows are sorted from oldest to newest. They contain no answers, and nothing that a person wrote.

    - **A split test** has the columns ``created``, ``session``, ``variant``, ``likes``, ``dislikes`` and ``neutrals``,
      the votes of no opinion.
    - **A side-by-side test** has the columns ``created``, ``session``, ``pair``, ``variant``, ``variant_shown``, the
      position of the variant's answer, and ``pick``, one of the ``PICK_`` constants.

    :param llmclient: The LLMClient.
    :param query: The query: the experiment and the range of days.
    :returns: The CSV, with a header row. It contains only the header if the LLMClient has never had an experiment.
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
    Return the file name of an experiment's CSV, e.g. ``stackademy-brevity-2026-12-20.csv``.

    :param llmclient: The LLMClient, whose name is the first part.
    :param experiment: The experiment's name, or None, for which ``experiment`` is used.
    :param today: The date to use. The default is the current date.
    :returns: The file name.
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
