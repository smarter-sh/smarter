"""
A page of an Interview's runs, for the web console's runs table, each with its record's answers.

:func:`build_runs_page` returns the runs that a user sees, newest first, a page at a time, with a cursor for the next
page. :func:`run_row` turns a run into a row: when it started and ended, its status, score and attempt, the person, and
each answer, with a field's typed value as text, e.g. an address on one line. An order adds its total, a triage its
route, and a run that was submitted what the submit tool said.
"""

from smarter.apps.core.account.models import UserProfile
from smarter.apps.frontoffice.interview.api.web.reports.contract import (
    InterviewRun,
    InterviewRunAnswer,
    InterviewRunsPage,
    InterviewRunsQuery,
)
from smarter.apps.frontoffice.interview.models import Interview, InterviewSession
from smarter.apps.frontoffice.interview.reports.scope import (
    in_range,
    record_of,
    report_scope,
    visible_runs,
)


###############################################################################
# The runs
###############################################################################
def run_row(run: InterviewSession) -> InterviewRun:
    """
    Return a run, and its record, as the runs page shows it.

    :param run: The run, with its LLMClient.
    :returns: The row.
    """
    row = InterviewRun(
        id=run.pk,
        llmclient=str(run.prompt.llmclient.name),  # type: ignore[attr-defined]
        started_at=run.created_at,  # type: ignore[attr-defined]
        finished_at=run.finished_at,
        status=run.status,  # type: ignore[arg-type]
        attempt=run.attempt,
        score=run.score,
        max_score=run.max_score,
        passed=run.passed,
    )
    record = record_of(run)
    if record is None:
        return row
    row.user = record.user
    for answer in record.answers:
        row.answers.append(
            InterviewRunAnswer(
                step=answer.step,
                question=answer.question,
                picks=answer.picks,
                other=answer.other,
                value=answer.value_text(),
            )
        )
    if record.order is not None:
        row.order_total = float(record.order.total)
    row.route = record.route
    if record.submission is not None:
        row.submission = record.submission.status
    return row


def build_runs_page(user_profile: UserProfile, interview: Interview, query: InterviewRunsQuery) -> InterviewRunsPage:
    """
    Return a page of an Interview's runs that a user sees, newest first.

    :param user_profile: The user's profile. They may read the Interview.
    :param interview: The Interview.
    :param query: The range, the page's size, and the run before which the page starts.
    :returns: The page, and the cursor of the next one.
    """
    scope = report_scope(user_profile, interview)
    runs = in_range(visible_runs(user_profile, interview, scope), query)
    if query.before is not None:
        runs = runs.filter(pk__lt=query.before)
    # one run more than the page, to learn whether there is a next page.
    window = list(runs.order_by("-pk")[: query.limit + 1])
    has_next_page = len(window) > query.limit
    page_runs = window[: query.limit]
    page = InterviewRunsPage(scope=scope)
    for run in page_runs:
        page.runs.append(run_row(run))
    if has_next_page:
        page.next_cursor = page_runs[-1].pk
    return page


__all__ = ["run_row", "build_runs_page"]
