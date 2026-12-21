"""
Test the Interview reports: who sees which runs, what the report adds up, the runs' pages, the CSV, and their api.

See :mod:`smarter.apps.interview.reports` and :mod:`smarter.apps.interview.api.web.reports`.
"""

import csv
import io
import secrets
from datetime import date, timedelta
from decimal import Decimal
from http import HTTPStatus

from django.test import Client
from django.urls import reverse
from django.utils import timezone

from smarter.apps.account.models import User, UserProfile
from smarter.apps.account.tests.factories import mortal_user_factory
from smarter.apps.account.tests.mixins import TestAccountMixin
from smarter.apps.interview.api.web.reports.contract import (
    SCHEMA_ID,
    SCHEMA_PATH,
    InterviewReportQuery,
    InterviewRunsQuery,
    contract_schema,
    contract_schema_json,
)
from smarter.apps.interview.api.web.reports.urls import (
    InterviewReportsApiWebReverseNames as Names,
)
from smarter.apps.interview.models import Interview, InterviewSession
from smarter.apps.interview.modes import (
    InterviewRecord,
    InterviewRecordAnswer,
    InterviewRecordFailure,
    InterviewRecordOrder,
    InterviewRecordOrderLine,
    InterviewRecordSubmission,
)
from smarter.apps.interview.reports import (
    build_report,
    build_runs_page,
    csv_cell,
    csv_filename,
    report_interview,
    report_scope,
    runs_csv,
)
from smarter.apps.interview.tests.helpers import interview_of
from smarter.apps.llmclient.models import LLMClient
from smarter.apps.prompt.models import Prompt
from smarter.lib.unittest.base_classes import SmarterTestBase


def order_record(interview: Interview, run: int, quantity: int, other: str = "Ada") -> InterviewRecord:
    """A finished order's record: some Margheritas, delivered to an address."""
    price = Decimal("12.5")
    line = InterviewRecordOrderLine(item="Margherita", quantity=quantity, price=price, total=price * quantity)
    record = InterviewRecord(
        interview=str(interview.name),
        version="1.0.0",
        mode="order",
        run=run,
        answers=[
            InterviewRecordAnswer(step="pizzas", question="Which pizzas would you like?", picks=["Margherita"]),
            InterviewRecordAnswer(step="address", question="Where should we deliver it?", other=other),
        ],
        order=InterviewRecordOrder(currency="EUR", lines=[line], total=line.total),
        submission=InterviewRecordSubmission(tool="place_order", status="accepted"),
    )
    return record


class TestInterviewReports(TestAccountMixin, SmarterTestBase):
    """An order's runs, in the LLMClients of its owner and of another user who may read it."""

    owner_profile: UserProfile
    other_user: User
    other_profile: UserProfile
    stranger: User
    stranger_profile: UserProfile
    interview: Interview
    owner_llmclient: LLMClient
    other_llmclient: LLMClient
    finished: InterviewSession
    other_finished: InterviewSession
    in_progress: InterviewSession

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        prefix = f"test_interview_reports_{secrets.token_hex(4)}"
        # the Interview's owner, who isn't a superuser, and another user of the account, who uses it too.
        cls.owner_profile = cls.non_admin_user_profile
        cls.other_user, _, cls.other_profile = mortal_user_factory(account=cls.account)
        cls.stranger, _, cls.stranger_profile = mortal_user_factory()
        cls.interview = interview_of("order.yaml")
        cls.interview.name = f"{prefix}_order"
        cls.interview.user_profile = cls.owner_profile
        cls.interview.sharing = Interview.SharingChoices.SHARED
        cls.interview.save()
        cls.owner_llmclient = LLMClient.objects.create(
            name=f"{prefix}_owner", user_profile=cls.owner_profile, interview=cls.interview
        )
        cls.other_llmclient = LLMClient.objects.create(
            name=f"{prefix}_other", user_profile=cls.other_profile, interview=cls.interview
        )
        cls.finished = cls.make_run(cls.owner_llmclient, cls.owner_profile, quantity=2)
        cls.other_finished = cls.make_run(cls.other_llmclient, cls.other_profile, quantity=1, other="=HYPERLINK(1)")
        cls.in_progress = cls.make_run(cls.owner_llmclient, cls.owner_profile, quantity=None)

    @classmethod
    def make_run(
        cls, llmclient: LLMClient, user_profile: UserProfile, quantity, other: str = "Ada"
    ) -> InterviewSession:
        """A run in a chat session of an LLMClient: finished with an order of a quantity, or in progress for None."""
        prompt = Prompt.objects.create(
            name=f"{llmclient.name}_{secrets.token_hex(4)}",
            session_key=secrets.token_hex(32),
            llmclient=llmclient,
            user_profile=user_profile,
            ip_address="192.168.1.1",
            user_agent="Mozilla/5.0",
            url="https://www.example.com/",
        )
        run = InterviewSession.objects.create(prompt=prompt, interview=cls.interview)
        if quantity is None:
            return run
        run.status = InterviewSession.Statuses.FINISHED
        run.finished_at = timezone.now()
        run.result = order_record(cls.interview, run.pk, quantity, other).model_dump(mode="json")
        run.save()
        return run

    @classmethod
    def tearDownClass(cls):
        try:
            Prompt.objects.filter(llmclient__in=[cls.owner_llmclient, cls.other_llmclient]).delete()
            cls.owner_llmclient.delete()
            cls.other_llmclient.delete()
            cls.interview.delete()
            UserProfile.objects.filter(pk__in=[cls.other_profile.pk, cls.stranger_profile.pk]).delete()
            cls.stranger_profile.account.delete()
            cls.other_user.delete()
            cls.stranger.delete()
        finally:
            super().tearDownClass()

    # -------------------------------------------------------------------------
    # who sees which runs
    # -------------------------------------------------------------------------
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

    # -------------------------------------------------------------------------
    # the report
    # -------------------------------------------------------------------------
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

    # -------------------------------------------------------------------------
    # the runs
    # -------------------------------------------------------------------------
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

    # -------------------------------------------------------------------------
    # the CSV
    # -------------------------------------------------------------------------
    def test_csv(self):
        """The CSV has one row per run, oldest first, and one column per step."""
        rows = list(csv.reader(io.StringIO(runs_csv(self.owner_profile, self.interview, InterviewReportQuery()))))
        header = rows[0]
        self.assertEqual(header[0], "run")
        self.assertEqual(header[-2:], ["pizzas", "address"])
        self.assertEqual(
            [row[0] for row in rows[1:]], [str(self.finished.pk), str(self.other_finished.pk), str(self.in_progress.pk)]
        )
        self.assertEqual(rows[1][-2:], ["Margherita", "Ada"])
        # the answer that a spreadsheet would run as a formula is text.
        self.assertEqual(rows[2][-1], "'=HYPERLINK(1)")

    def test_csv_cell(self):
        """A cell that starts as a formula does is escaped, and None is empty."""
        self.assertEqual(csv_cell(None), "")
        self.assertEqual(csv_cell(3), "3")
        self.assertEqual(csv_cell("+1 555"), "'+1 555")
        self.assertEqual(csv_cell("@SUM(A1)"), "'@SUM(A1)")

    def test_csv_filename(self):
        """The file is named after the Interview and the day."""
        self.assertEqual(csv_filename(self.interview, date(2026, 12, 20)), f"{self.interview.name}-runs-2026-12-20.csv")

    # -------------------------------------------------------------------------
    # the api
    # -------------------------------------------------------------------------
    def client_of(self, user) -> Client:
        """A client signed in as a user."""
        client = Client()
        client.force_login(user)
        self.addCleanup(client.logout)
        return client

    def test_report_api(self):
        """The report is the owner's JSON, camelCase."""
        url = reverse(f"{Names.namespace}:{Names.report}", kwargs={"interview_id": self.interview.pk})
        response = self.client_of(self.non_admin_user).get(url)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        data = response.json()
        self.assertEqual(data["interviewId"], self.interview.pk)
        self.assertEqual(data["runs"]["inProgress"], 1)
        self.assertEqual(data["order"]["orders"], 2)

    def test_runs_api(self):
        """A page of runs, with the next page's cursor."""
        url = reverse(f"{Names.namespace}:{Names.runs}", kwargs={"interview_id": self.interview.pk})
        response = self.client_of(self.non_admin_user).get(url, {"limit": 1})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        data = response.json()
        self.assertEqual(len(data["runs"]), 1)
        self.assertEqual(data["nextCursor"], self.in_progress.pk)

    def test_csv_api(self):
        """The CSV is an attachment, named after the Interview."""
        url = reverse(f"{Names.namespace}:{Names.csv}", kwargs={"interview_id": self.interview.pk})
        response = self.client_of(self.non_admin_user).get(url)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertTrue(response["Content-Type"].startswith("text/csv"))
        self.assertIn(f'filename="{self.interview.name}-runs-', response["Content-Disposition"])
        self.assertIn("pizzas", response.content.decode())

    def test_api_refuses_a_stranger_and_a_bad_query(self):
        """A user who may not read the Interview gets 404 from every endpoint, and an invalid range gets 400."""
        stranger = self.client_of(self.stranger)
        for name in (Names.report, Names.runs, Names.csv):
            url = reverse(f"{Names.namespace}:{name}", kwargs={"interview_id": self.interview.pk})
            self.assertEqual(stranger.get(url).status_code, HTTPStatus.NOT_FOUND, name)
            response = self.client_of(self.non_admin_user).get(url, {"start": "not a date"})
            self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, name)


class TestInterviewReportSections(TestAccountMixin, SmarterTestBase):
    """The sections of a report that only some modes have: a quiz's scores, a triage's routes, a checklist's failures."""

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


class TestInterviewReportsContract(SmarterTestBase):
    """The contract's JSON Schema, and that the committed one is current."""

    def test_schema_is_current(self):
        committed = SCHEMA_PATH.read_text(encoding="utf-8")
        self.assertEqual(
            contract_schema_json(),
            committed,
            "interview-reports.schema.json is out of date. Run `make interview-reports-contract`, and commit it.",
        )

    def test_schema(self):
        schema = contract_schema()
        self.assertEqual(schema["$id"], SCHEMA_ID)
        for name in ("InterviewReport", "InterviewRunsPage", "InterviewReportQuery", "InterviewRunsQuery"):
            self.assertIn(name, schema["$defs"])
