"""Test what an Interview's runs add up to: :mod:`smarter.apps.frontoffice.interview.reports.summary`."""

import secrets
from datetime import date, timedelta

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.interview.api.web.reports.contract import (
    InterviewReportQuery,
)
from smarter.apps.frontoffice.interview.models import Interview, InterviewSession
from smarter.apps.frontoffice.interview.modes import (
    InterviewRecord,
    InterviewRecordFailure,
    InterviewRecordSubmission,
)
from smarter.apps.frontoffice.interview.reports import (
    build_report,
)
from smarter.apps.frontoffice.interview.reports.tests.helpers import (
    InterviewReportsTestBase,
)
from smarter.apps.frontoffice.interview.tests.helpers import interview_of
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestSummary(InterviewReportsTestBase):
    """Test an order's report, and the report of a range of days."""

    def test_report(self):
        """The owner's report counts every run, and adds up the records of those that ended."""
        report = build_report(self.owner_profile, self.interview, InterviewReportQuery())
        self.assertEqual(report.scope, "interview")
        self.assertEqual(report.runs.started, 3)
        self.assertEqual(report.runs.finished, 2)
        self.assertEqual(report.runs.in_progress, 1)
        self.assertEqual(report.runs.submitted, 2)
        assert report.order is not None
        self.assertEqual(report.order.currency, "EUR")
        self.assertEqual(report.order.orders, 2)
        self.assertEqual(report.order.total, 37.5)
        self.assertEqual(report.order.items[0].quantity, 3)
        pizzas = report.steps[0]
        self.assertEqual(pizzas.step, "pizzas")
        self.assertEqual(pizzas.answers, 2)
        self.assertEqual(pizzas.options[0].text, "Margherita")
        self.assertEqual(pizzas.options[0].picks, 2)
        self.assertEqual(report.steps[1].written, 2)
        self.assertIsNone(report.quiz)

    def test_report_of_a_range(self):
        """A range that ends before the runs started has none of them."""
        last_week = date.today() - timedelta(days=7)
        report = build_report(self.owner_profile, self.interview, InterviewReportQuery(end=last_week))
        self.assertEqual(report.runs.started, 0)
        report = build_report(self.owner_profile, self.interview, InterviewReportQuery(start=last_week))
        self.assertEqual(report.runs.started, 3)


class TestInterviewReportSections(TestAccountMixin, SmarterTestBase):
    """Test the sections of a report that only some modes have: a quiz's scores, a triage's routes, a checklist's failures."""

    def interview_with_runs(self, filename: str, runs: list[dict]) -> Interview:
        """An Interview of a test manifest, owned by the class's admin, with runs of the given fields."""
        interview = interview_of(filename)
        interview.name = f"test_interview_report_sections_{secrets.token_hex(4)}"
        interview.user_profile = self.user_profile
        interview.save()
        self.addCleanup(interview.delete)
        llmclient = LLMClient.objects.create(
            name=f"{interview.name}_client", user_profile=self.user_profile, interview=interview
        )
        self.addCleanup(llmclient.delete)
        for fields in runs:
            prompt = Prompt.objects.create(
                name=f"{interview.name}_{secrets.token_hex(4)}",
                session_key=secrets.token_hex(32),
                llmclient=llmclient,
                user_profile=self.user_profile,
                ip_address="192.168.1.1",
                user_agent="Mozilla/5.0",
                url="https://www.example.com/",
            )
            self.addCleanup(prompt.delete)
            InterviewSession.objects.create(prompt=prompt, interview=interview, **fields)
        return interview

    def record(self, interview_name: str, mode: str, **fields) -> dict:
        """A record's JSON."""
        record = InterviewRecord(interview=interview_name, version="1.0.0", mode=mode, run=1, **fields)
        return record.model_dump(mode="json")

    def test_quiz(self):
        """A quiz's report has its runs' average score, and how many passed and failed."""
        finished = InterviewSession.Statuses.FINISHED
        interview = self.interview_with_runs(
            "quiz.yaml",
            [
                {"status": finished, "score": 4, "max_score": 4, "passed": True},
                {"status": finished, "score": 1, "max_score": 4, "passed": False},
                {"status": InterviewSession.Statuses.TIMED_OUT, "score": 0, "max_score": 2, "passed": False},
            ],
        )
        report = build_report(self.user_profile, interview, InterviewReportQuery())
        self.assertEqual(report.runs.timed_out, 1)
        assert report.quiz is not None
        self.assertEqual(report.quiz.graded, 3)
        self.assertEqual(report.quiz.passed, 1)
        self.assertEqual(report.quiz.failed, 2)
        self.assertEqual(report.quiz.average_percent, round((100 + 25 + 0) / 3, 1))

    def test_triage_and_checklist(self):
        """A triage's report counts its outcomes, and a checklist's its failed checks, most first."""
        finished = InterviewSession.Statuses.FINISHED
        name = "sections"
        failure = InterviewRecordFailure(step="exits", check="The fire exits are clear.", note="A box blocks one.")
        rejected = InterviewRecordSubmission(tool="file_report", status="rejected", reason="Closed.")
        interview = self.interview_with_runs(
            "triage.yaml",
            [
                {"status": finished, "result": self.record(name, "triage", outcome="billing", route="billing")},
                {"status": finished, "result": self.record(name, "triage", outcome="billing", route="billing")},
                {"status": finished, "result": self.record(name, "triage", outcome="courses", route="instructors")},
                {"status": finished, "result": self.record(name, "checklist", failures=[failure], submission=rejected)},
                {"status": finished, "result": {"not": "a record"}},
            ],
        )
        report = build_report(self.user_profile, interview, InterviewReportQuery())
        self.assertEqual([(row.outcome, row.runs) for row in report.routes], [("billing", 2), ("courses", 1)])
        self.assertEqual(report.routes[1].route, "instructors")
        self.assertEqual([(row.step, row.failures) for row in report.failures], [("exits", 1)])
        self.assertEqual(report.runs.rejected, 1)
        self.assertEqual(report.runs.finished, 5)
