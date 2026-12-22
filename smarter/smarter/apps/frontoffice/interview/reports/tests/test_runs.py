"""Test a page of an Interview's runs: :mod:`smarter.apps.frontoffice.interview.reports.runs`."""

from smarter.apps.frontoffice.interview.api.web.reports.contract import (
    InterviewRunsQuery,
)
from smarter.apps.frontoffice.interview.reports import (
    build_runs_page,
)
from smarter.apps.frontoffice.interview.reports.tests.helpers import (
    InterviewReportsTestBase,
)


class TestRuns(InterviewReportsTestBase):
    """Test the runs, newest first, a page at a time."""

    def test_runs_page(self):
        """The runs come newest first, a page at a time, and each one that ended has its record."""
        first = build_runs_page(self.owner_profile, self.interview, InterviewRunsQuery(limit=2))
        self.assertEqual([run.id for run in first.runs], [self.in_progress.pk, self.other_finished.pk])
        self.assertEqual(first.runs[0].answers, [])
        self.assertEqual(first.runs[1].order_total, 12.5)
        self.assertEqual(first.runs[1].submission, "accepted")
        self.assertEqual(first.next_cursor, self.other_finished.pk)
        last = build_runs_page(
            self.owner_profile, self.interview, InterviewRunsQuery(limit=2, before=first.next_cursor)
        )
        self.assertEqual([run.id for run in last.runs], [self.finished.pk])
        self.assertIsNone(last.next_cursor)
