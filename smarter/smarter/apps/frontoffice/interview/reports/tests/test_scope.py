"""Test which of an Interview's runs a user sees in its reports: :mod:`smarter.apps.frontoffice.interview.reports.scope`."""

from smarter.apps.frontoffice.interview.api.web.reports.contract import (
    InterviewReportQuery,
)
from smarter.apps.frontoffice.interview.reports import (
    build_report,
    report_interview,
    report_scope,
)
from smarter.apps.frontoffice.interview.reports.tests.helpers import (
    InterviewReportsTestBase,
)


class TestScope(InterviewReportsTestBase):
    """Test who sees which runs: the owner, another user of the account, and a stranger."""

    def test_scopes(self):
        """A superuser sees every run, the owner every run, and another user only their own LLMClients' runs."""
        self.assertEqual(report_scope(self.user_profile, self.interview), "all")
        self.assertEqual(report_scope(self.owner_profile, self.interview), "interview")
        self.assertEqual(report_scope(self.other_profile, self.interview), "llmclients")

    def test_a_user_who_may_not_read_it_finds_nothing(self):
        """A user of another account may not read the Interview, so there is nothing to report on."""
        self.assertIsNone(report_interview(self.stranger_profile, self.interview.pk))
        self.assertEqual(report_interview(self.other_profile, self.interview.pk), self.interview)

    def test_another_user_sees_their_own_llmclients_runs(self):
        """A user who doesn't own the Interview sees only the runs of the LLMClients that they own."""
        report = build_report(self.other_profile, self.interview, InterviewReportQuery())
        self.assertEqual(report.runs.started, 1)
        self.assertEqual([row.name for row in report.llmclients], [self.other_llmclient.name])
