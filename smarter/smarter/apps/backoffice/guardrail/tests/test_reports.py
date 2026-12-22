"""
Test the Guardrail reports as the web console's Reports page calls them.

:mod:`smarter.apps.backoffice.guardrail.api.web.reports` and :mod:`smarter.apps.backoffice.guardrail.reports.events`.
"""

import logging as python_logging
from datetime import timedelta
from http import HTTPStatus
from unittest.mock import patch

from django.conf import settings
from django.test import Client, RequestFactory
from django.urls import resolve, reverse
from pydantic import ValidationError

from smarter.apps.backoffice.guardrail.api.web.reports import views
from smarter.apps.backoffice.guardrail.api.web.reports.contract import (
    MAX_PAGE_SIZE,
    SCHEMA_ID,
    SCHEMA_PATH,
    GuardrailDetailReport,
    GuardrailEventsPage,
    GuardrailReviewRequest,
    GuardrailReviewResult,
    GuardrailSummaryReport,
    GuardrailSummaryRow,
    contract_schema,
    contract_schema_json,
)
from smarter.apps.backoffice.guardrail.api.web.reports.urls import (
    GuardrailReportsApiWebReverseNames as Names,
)
from smarter.apps.backoffice.guardrail.models import Guardrail, GuardrailEvent
from smarter.apps.backoffice.guardrail.reports.events import earliest_day, summary_key
from smarter.apps.backoffice.guardrail.services import GuardrailPipeline
from smarter.apps.backoffice.guardrail.tasks import EVENT_RETENTION_DAYS
from smarter.apps.backoffice.guardrail.tests.base_classes import (
    FakeGuardrailClient,
    fake_client,
    input_messages,
)
from smarter.apps.backoffice.guardrail.tests.event_fixtures import (
    PROMPT,
    GuardrailEventsTestBase,
)
from smarter.apps.core.account.models import User
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings
from smarter.common.const import SmarterEnvironments
from smarter.lib import json
from smarter.lib.reports.periods import today_utc
from smarter.lib.reports.remainder import UNATTRIBUTED
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase

CSRF_MODULE = "smarter.lib.django.middleware.csrf"

COUNT_FIELDS = ("events", "findings", "errors", "blocked", "redacted", "monitored")


def url(name: str, **kwargs) -> str:
    """The url of a report."""
    retval = reverse(f"{Names.namespace}:{name}", kwargs=kwargs)
    return retval


class TestGuardrailReportsContract(SmarterTestBase):
    """The contract's JSON, and that its committed schema is current."""

    def test_schema_is_current(self):
        committed = SCHEMA_PATH.read_text(encoding="utf-8")
        self.assertEqual(
            contract_schema_json(),
            committed,
            "guardrail-reports.schema.json is out of date. Run `make guardrail-reports-contract`, and commit it.",
        )

    def test_schema(self):
        schema = contract_schema()
        self.assertEqual(schema["$id"], SCHEMA_ID)
        for name in (
            "GuardrailSummaryReport",
            "GuardrailDetailReport",
            "GuardrailEventsPage",
            "GuardrailReviewRequest",
        ):
            self.assertIn(name, schema["$defs"])
        self.assertIn("nextCursor", schema["$defs"]["GuardrailEventsPage"]["required"])

    def test_review_is_limited(self):
        with self.assertRaises(ValidationError):
            GuardrailReviewRequest(event_ids=[])
        with self.assertRaises(ValidationError):
            GuardrailReviewRequest(event_ids=list(range(MAX_PAGE_SIZE + 1)))

    def test_urls(self):
        self.assertEqual(Names.namespace, "api:web:guardrail:reports")
        cases = (
            (url(Names.summary), "summary/", views.GuardrailSummaryView),
            (url(Names.detail, guardrail_id=7), "detail/7/", views.GuardrailDetailView),
            (url(Names.events), "events/", views.GuardrailReportEventsView),
            (url(Names.review), "events/review/", views.GuardrailReviewView),
        )
        for path, suffix, view in cases:
            self.assertEqual(path, f"/api/web/guardrail/reports/{suffix}")
            self.assertIs(resolve(path).func.view_class, view)  # type: ignore[attr-defined]


class TestGuardrailReports(GuardrailEventsTestBase):
    """The reports, through their api, as each of the accounts' users."""

    def request(self, user: User, path: str, status: int = HTTPStatus.OK, **query) -> SmarterDictType:
        """Get a report as a user, assert its status, and return its JSON."""
        client = Client()
        client.force_login(user)
        self.addCleanup(client.logout)
        response = client.get(path, query)
        self.assertEqual(response.status_code, status, response.content)
        return json.loads(response.content)

    def review(self, user: User, body: object, status: int = HTTPStatus.OK) -> SmarterDictType:
        """Mark events as reviewed as a user, assert the status, and return the JSON."""
        client = Client()
        client.force_login(user)
        self.addCleanup(client.logout)
        response = client.post(url(Names.review), data=json.dumps(body), content_type="application/json")
        self.assertEqual(response.status_code, status, response.content)
        return json.loads(response.content)

    def summary(self, user: User, **query) -> GuardrailSummaryReport:
        """The summary, as a user sees it."""
        return GuardrailSummaryReport.model_validate(self.request(user, url(Names.summary), **query))

    def detail(self, user: User, guardrail: Guardrail, **query) -> GuardrailDetailReport:
        """A guardrail's detail, as a user sees it."""
        path = url(Names.detail, guardrail_id=guardrail.pk)
        return GuardrailDetailReport.model_validate(self.request(user, path, **query))

    def page(self, user: User, **query) -> GuardrailEventsPage:
        """A page of events, as a user sees it."""
        return GuardrailEventsPage.model_validate(self.request(user, url(Names.events), **query))

    def row(self, report: GuardrailSummaryReport, name: str) -> GuardrailSummaryRow:
        """A guardrail's row of the summary."""
        rows = [row for row in report.guardrails if row.name == name]
        self.assertEqual(len(rows), 1, name)
        return rows[0]

    def error(self, guardrail: Guardrail) -> None:
        """Run a guardrail whose LLM provider is unavailable on one of the LLMClient's prompts."""
        with fake_client(FakeGuardrailClient(fail=True)):
            GuardrailPipeline([guardrail], llmclient=self.llmclient).run_pre(input_messages(PROMPT))

    def test_summary(self):
        """Every guardrail has a row, its counts add up, and the totals are the rows'."""
        blocker = self.new_guardrail("test_reports_blocker", user_profile=self.member_profile)
        monitor = self.new_guardrail("test_reports_monitor", user_profile=self.member_profile, mode="monitor")
        self.new_guardrail("test_reports_idle", user_profile=self.member_profile)
        failing = self.new_guardrail(
            "test_reports_failing",
            user_profile=self.member_profile,
            strategy="llm_judge",
            config={"judgePrompt": "{text}"},
            threshold=0.8,
            fail_closed=True,
        )
        self.trigger(blocker)
        self.trigger(monitor)
        flagged = self.trigger(self.shared_guardrail)
        self.error(failing)

        report = self.summary(self.member_user)
        self.assertEqual(report.scope, "own")
        self.assertEqual(report.totals.events, 4)
        self.assertEqual(report.totals.findings, 3)
        self.assertEqual(report.totals.errors, 1)
        for field in COUNT_FIELDS:
            added_up = sum(getattr(row, field) for row in report.guardrails)
            self.assertEqual(added_up, getattr(report.totals, field), field)

        self.assertEqual(self.row(report, "test_reports_blocker").blocked, 1)
        self.assertEqual(self.row(report, "test_reports_monitor").monitored, 1)
        idle = self.row(report, "test_reports_idle")
        self.assertEqual(idle.events, 0)
        self.assertIsNone(idle.last_event_at)
        failed = self.row(report, "test_reports_failing")
        self.assertEqual((failed.findings, failed.errors, failed.blocked), (0, 1, 1))
        shared = self.row(report, self.shared_guardrail.name)
        self.assertEqual(shared.awaiting_review, 1)
        self.assertEqual(shared.last_event_at, flagged.created_at)
        self.assertEqual(report.awaiting_review, 1)

    def test_summary_of_another_account(self):
        """The shared guardrail's owner sees its row, without the department's events."""
        self.trigger(self.shared_guardrail)
        shared = self.row(self.summary(self.org_user), self.shared_guardrail.name)
        self.assertEqual((shared.events, shared.awaiting_review), (0, 0))
        self.assertIsNone(shared.last_event_at)
        admins = self.summary(self.dept_admin_user)
        self.assertEqual(admins.scope, "account")
        self.assertEqual(self.row(admins, self.shared_guardrail.name).events, 1)

    def test_deleted_and_renamed_guardrails(self):
        """A deleted guardrail keeps its row, by name, and a renamed one has one row."""
        deleted = self.new_guardrail("test_reports_deleted", user_profile=self.member_profile)
        event = self.trigger(deleted)
        deleted.delete()
        renamed = self.new_guardrail("test_reports_renamed", user_profile=self.member_profile)
        self.trigger(renamed)
        GuardrailEvent.objects.filter(guardrail=renamed).update(guardrail_name="test_reports_old_name")
        self.trigger(renamed)

        report = self.summary(self.member_user)
        row = self.row(report, "test_reports_deleted")
        self.assertIsNone(row.guardrail_id)
        self.assertEqual(row.events, 1)
        self.assertEqual(self.row(report, "test_reports_renamed").events, 2)
        page = self.page(self.member_user, deletedGuardrail="test_reports_deleted")
        self.assertEqual([e.id for e in page.events], [event.pk])
        self.assertEqual(summary_key({"guardrail_id": 3, "guardrail_name": "x"}), (3, ""))

    def test_retention(self):
        """A range starts no earlier than the events are kept, but the backlog has every day's."""
        self.flag(self.shared_guardrail, days_old=EVENT_RETENTION_DAYS + 10)
        earliest = earliest_day(today_utc())
        too_early = (earliest - timedelta(days=30)).isoformat()
        report = self.summary(self.member_user, start=too_early)
        self.assertEqual(report.start, earliest)
        self.assertEqual(report.earliest, earliest)
        self.assertEqual(report.totals.events, 0)
        self.assertEqual(self.row(report, self.shared_guardrail.name).awaiting_review, 1)
        detail = self.detail(self.member_user, self.shared_guardrail)
        self.assertEqual((detail.totals.events, detail.awaiting_review), (0, 1))
        self.assertEqual(len(self.page(self.member_user, review="awaiting").events), 1)

    def test_detail(self):
        """The periods and every breakdown add up to the totals."""
        self.flag(self.shared_guardrail)
        self.flag(self.shared_guardrail, days_old=3)
        self.flag(self.shared_guardrail, proxy=self.proxy, account=self.dept_account)
        for granularity in ("day", "week"):
            report = self.detail(self.dept_admin_user, self.shared_guardrail, granularity=granularity)
            self.assertEqual(report.totals.events, 3)
            for rows in (report.periods, report.outcomes, report.stages, report.severities, report.sources):
                for field in COUNT_FIELDS:
                    self.assertEqual(sum(getattr(row, field) for row in rows), getattr(report.totals, field))
        daily = self.detail(self.dept_admin_user, self.shared_guardrail)
        self.assertEqual(len(daily.periods), 30)
        self.assertEqual(daily.periods[-1].start, today_utc())
        sources = [(row.kind, row.source_id, row.events) for row in daily.sources]
        self.assertEqual(sources, [("llmclient", self.llmclient.pk, 2), ("proxy", self.proxy.pk, 1)])
        self.assertEqual([row.disposition for row in daily.outcomes], ["flagged"])

    def test_detail_of_a_deleted_source(self):
        """A superuser's sources have a row for the events of a deleted LLMClient."""
        llmclient = LLMClient.objects.create(
            sharing="shared", name="test_reports_source", user_profile=self.member_profile
        )
        event = self.trigger(self.shared_guardrail, llmclient=llmclient)
        llmclient.delete()
        report = self.detail(self.admin_user, self.shared_guardrail)
        self.assertEqual([(row.kind, row.name) for row in report.sources], [(None, UNATTRIBUTED)])
        page = self.page(self.admin_user, guardrail=self.shared_guardrail.pk)
        self.assertEqual([(e.id, e.source_kind, e.source_name) for e in page.events], [(event.pk, None, "")])

    def test_detail_not_found(self):
        """Another account's guardrail is not found, unless it screened the user's prompts."""
        private = self.new_guardrail("test_reports_private", user_profile=self.member_profile)
        path = url(Names.detail, guardrail_id=private.pk)
        self.request(self.org_user, path, status=HTTPStatus.NOT_FOUND)
        self.trigger(private, proxy=self.proxy, account=self.dept_account)
        self.assertEqual(self.detail(self.org_user, private).totals.events, 1)

    def test_bad_queries(self):
        """A range that can't be reported, and an invalid field, are 400s."""
        detail = url(Names.detail, guardrail_id=self.shared_guardrail.pk)
        for path in (url(Names.summary), detail):
            for query in (
                {"start": "2026-02-01", "end": "2026-01-01"},
                {"start": "2020-01-01", "end": "2020-02-01"},
            ):
                error = self.request(self.member_user, path, status=HTTPStatus.BAD_REQUEST, **query)
                self.assertEqual(error["error"], views.INVALID_RANGE)
            self.request(self.member_user, path, status=HTTPStatus.BAD_REQUEST, start="yesterday")
        self.request(self.member_user, detail, status=HTTPStatus.BAD_REQUEST, granularity="year")
        self.request(self.member_user, url(Names.events), status=HTTPStatus.BAD_REQUEST, limit="0")

    def test_events(self):
        """Events are newest first, paged, filtered, and only those that the user may see."""
        blocker = self.new_guardrail("test_reports_events", user_profile=self.member_profile)
        first = self.trigger(self.shared_guardrail)
        second = self.trigger(blocker)
        third = self.trigger(self.shared_guardrail)
        other = self.trigger(self.shared_guardrail, proxy=self.proxy, account=self.dept_account)

        page = self.page(self.member_user, limit=2)
        self.assertEqual([e.id for e in page.events], [third.pk, second.pk])
        self.assertEqual(page.awaiting_review, 2)
        last = self.page(self.member_user, limit=2, before=page.next_cursor)
        self.assertEqual([e.id for e in last.events], [first.pk])
        self.assertIsNone(last.next_cursor)

        event = page.events[0]
        self.assertEqual(event.excerpt, PROMPT)
        self.assertEqual((event.source_kind, event.source_name), ("llmclient", self.llmclient.name))
        self.assertTrue(event.awaiting_review)

        cases: list[tuple[SmarterDictType, list[int]]] = [
            ({"guardrail": blocker.pk}, [second.pk]),
            ({"disposition": "blocked"}, [second.pk]),
            ({"category": "custom", "review": "awaiting"}, [other.pk, third.pk, first.pk]),
            ({"proxy": self.proxy.pk}, [other.pk]),
            ({"llmclient": self.llmclient.pk}, [third.pk, second.pk, first.pk]),
            ({"review": "reviewed"}, []),
        ]
        for query, expected in cases:
            with self.subTest(query=query):
                self.assertEqual([e.id for e in self.page(self.dept_admin_user, **query).events], expected)
        self.assertEqual(self.page(self.peer_user).events, [])

    def test_review(self):
        """A review records who and when, once, and only of events that the user may see."""
        event = self.trigger(self.shared_guardrail)
        result = GuardrailReviewResult.model_validate(self.review(self.org_user, {"eventIds": [event.pk]}))
        self.assertEqual(result.reviewed, 0)
        event.refresh_from_db()
        self.assertFalse(event.reviewed)

        result = GuardrailReviewResult.model_validate(self.review(self.dept_admin_user, {"eventIds": [event.pk]}))
        self.assertEqual((result.reviewed, result.awaiting_review), (1, 0))
        again = GuardrailReviewResult.model_validate(self.review(self.admin_user, {"eventIds": [event.pk]}))
        self.assertEqual(again.reviewed, 0)
        event.refresh_from_db()
        self.assertEqual(event.reviewed_by, self.dept_admin_user)

        page = self.page(self.member_user, review="reviewed")
        self.assertEqual([e.reviewed_by for e in page.events], [self.dept_admin_user.username])
        self.assertIsNotNone(page.events[0].reviewed_at)
        self.assertFalse(page.events[0].awaiting_review)

    def test_only_administrators_review(self):
        """The LLMClient's owner sees its events, but may not mark them as reviewed."""
        event = self.trigger(self.shared_guardrail)
        error = self.review(self.member_user, {"eventIds": [event.pk]}, status=HTTPStatus.FORBIDDEN)
        self.assertEqual(error["error"], views.REVIEW_FORBIDDEN)
        event.refresh_from_db()
        self.assertFalse(event.reviewed)
        cases = ((self.member_user, False), (self.dept_admin_user, True), (self.admin_user, True))
        for user, can_review in cases:
            page = self.page(user, llmclient=self.llmclient.pk)
            self.assertEqual([e.can_review for e in page.events], [can_review], user)

    def test_review_of_a_bad_body(self):
        bodies: list[object] = [{}, {"eventIds": []}, {"eventIds": ["x"]}, [1]]
        for body in bodies:
            self.review(self.dept_admin_user, body, status=HTTPStatus.BAD_REQUEST)

    def test_review_needs_a_csrf_token(self):
        """
        On a deployed platform, another site can't mark events as reviewed with the user's session.

        The local environment skips the check, so the middleware runs with a copy of the settings whose environment
        is prod.
        """
        deployed = smarter_settings.model_copy(update={"environment": SmarterEnvironments.PROD})
        event = self.trigger(self.shared_guardrail)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.dept_admin_user)
        body = json.dumps({"eventIds": [event.pk]})
        with patch(f"{CSRF_MODULE}.smarter_settings", deployed):
            refused = client.post(url(Names.review), data=body, content_type="application/json")
            event.refresh_from_db()
            self.assertFalse(event.reviewed)
            token = "a" * 32
            client.cookies[settings.CSRF_COOKIE_NAME] = token
            accepted = client.post(
                url(Names.review), data=body, content_type="application/json", HTTP_X_CSRFTOKEN=token
            )
        self.assertEqual(refused.status_code, HTTPStatus.FORBIDDEN)
        self.assertEqual(accepted.status_code, HTTPStatus.OK)

    def test_excerpts_are_not_logged(self):
        """Listing and reviewing events logs nothing of a prompt."""
        event = self.trigger(self.shared_guardrail)
        with self.assertLogs(level=python_logging.DEBUG) as logs:
            python_logging.getLogger().debug("at least one entry")
            self.page(self.member_user)
            self.review(self.dept_admin_user, {"eventIds": [event.pk]})
        self.assertNotIn("forbidden plan", "\n".join(logs.output))

    def test_not_signed_in(self):
        """An anonymous request gets no report, and a user without a profile a 401."""
        for name in (Names.summary, Names.events):
            response = Client().get(url(name))
            self.assertNotEqual(response.status_code, HTTPStatus.OK)
        request = RequestFactory().get("/")
        cases: tuple[tuple[type, str, SmarterDictType], ...] = (
            (views.GuardrailSummaryView, "get", {}),
            (views.GuardrailDetailView, "get", {"guardrail_id": 1}),
            (views.GuardrailReportEventsView, "get", {}),
            (views.GuardrailReviewView, "post", {}),
        )
        for view_class, method, kwargs in cases:
            view = type("NoProfile", (view_class,), {"user_profile": None})()
            response = getattr(view, method)(request, **kwargs)
            self.assertEqual(response.status_code, HTTPStatus.UNAUTHORIZED)
