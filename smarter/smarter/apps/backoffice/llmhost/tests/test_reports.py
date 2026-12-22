"""Test the LLMHosts report: its builder, :mod:`smarter.apps.backoffice.llmhost.reports.hosts`, its contract and its api."""

from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal
from http import HTTPStatus
from typing import get_args

from django.test import Client
from django.urls import reverse

from smarter.apps.backoffice.llmhost.api.web.reports.contract import (
    MAX_EVENTS,
    SCHEMA_ID,
    SCHEMA_PATH,
    LLMHostReportEventType,
    LLMHostReportRow,
    LLMHostReportStatus,
    LLMHostsQuery,
    LLMHostsReport,
    contract_schema,
    contract_schema_json,
)
from smarter.apps.backoffice.llmhost.api.web.reports.urls import (
    LLMHostReportsApiWebReverseNames as Names,
)
from smarter.apps.backoffice.llmhost.api.web.reports.views import INVALID_RANGE
from smarter.apps.backoffice.llmhost.manifest.enum import (
    SAMLLMHostEventType,
    SAMLLMHostStatusEnum,
)
from smarter.apps.backoffice.llmhost.models import LLMHost, LLMHostCompute, LLMHostEvent
from smarter.apps.backoffice.llmhost.reports.hosts import build_llmhosts_report
from smarter.apps.backoffice.llmhost.tests.base_classes import LLMHostTestBase
from smarter.apps.core.account.models import (
    Account,
    Charge,
    ChargeTypes,
    User,
    UserProfile,
)
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.lib import json
from smarter.lib.reports.periods import UsageQueryError
from smarter.lib.unittest.base_classes import SmarterTestBase

START = date(2026, 4, 1)
END = date(2026, 4, 30)


def at(day: int, hour: int = 0, month: int = 4) -> datetime:
    """A time in April 2026, in UTC."""
    return datetime(2026, month, day, hour, tzinfo=dt_timezone.utc)


class TestLLMHostReportsContract(SmarterTestBase):
    """The contract's JSON, and that its committed schema is current."""

    def test_schema_is_current(self):
        committed = SCHEMA_PATH.read_text(encoding="utf-8")
        self.assertEqual(
            json.loads(committed),
            contract_schema(),
            "llmhost-reports.schema.json is out of date. Run `make llmhost-reports-contract`, and commit it.",
        )
        self.assertEqual(contract_schema_json(), committed)
        self.assertTrue(SCHEMA_ID.endswith("llmhost-reports.schema.json"))

    def test_the_literals_are_the_enums(self):
        self.assertEqual(sorted(get_args(LLMHostReportStatus)), sorted(SAMLLMHostStatusEnum.all()))
        self.assertEqual(sorted(get_args(LLMHostReportEventType)), sorted(SAMLLMHostEventType.all()))


class TestLLMHostsReport(LLMHostTestBase):
    """
    Two LLMHosts in April 2026 (UTC), and their compute's charges.

    The first, the non-admin user's, was launched on March 31st, was active from April 1st 06:00 to April 2nd 06:00,
    then failed, and was destroyed on April 2nd 18:00. The second, the admin's, was never launched. The compute, the
    admin's, was charged three hours of its one node on April 1st, and an hour on May 1st.
    """

    served: LLMHost
    idle: LLMHost
    compute: LLMHostCompute
    other_user: User
    other_account: Account
    other_user_profile: UserProfile

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.other_user, cls.other_account, cls.other_user_profile = mortal_user_factory()
        cls.served = cls.create_llmhost(
            f"test_report_served_{cls.hash_suffix}", user_profile=cls.non_admin_user_profile
        )
        cls.idle = cls.create_llmhost(f"test_report_idle_{cls.hash_suffix}")
        cls.compute = LLMHostCompute.objects.create(
            name=f"test_report_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            instance_type="g6.2xlarge",
            price_per_hour=Decimal("1.5"),
        )
        LLMHost.objects.filter(pk=cls.served.pk).update(compute=cls.compute)
        history = (
            (at(31, month=3), SAMLLMHostEventType.LAUNCHED, SAMLLMHostStatusEnum.PENDING),
            (at(1, 6), SAMLLMHostEventType.STATUS_CHANGED, SAMLLMHostStatusEnum.ACTIVE),
            (at(2, 6), SAMLLMHostEventType.ERROR, SAMLLMHostStatusEnum.ERROR),
            (at(2, 18), SAMLLMHostEventType.DESTROYED, SAMLLMHostStatusEnum.INACTIVE),
        )
        for created_at, event_type, status in history:
            cls.served.status = status.value
            event = cls.served.record_event(event_type.value, f"to {status.value}")
            LLMHostEvent.objects.filter(pk=event.pk).update(created_at=created_at)
        for created_at in (at(1, 6), at(1, 7), at(1, 8), at(1, 6, month=5)):
            charge = Charge.objects.create(
                resource_locator=cls.compute.record_locator,
                charge_type=ChargeTypes.COMPUTE.value,
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                total_cost=Decimal("1.5"),
            )
            Charge.objects.filter(pk=charge.pk).update(created_at=created_at)

    @classmethod
    def tearDownClass(cls):
        try:
            Charge.objects.filter(resource_locator=cls.compute.record_locator).delete()
            LLMHostEvent.objects.filter(llmhost_name=cls.served.name).delete()
            LLMHost.objects.filter(pk__in=[cls.served.pk, cls.idle.pk]).delete()
            LLMHostCompute.objects.filter(pk=cls.compute.pk).delete()
            factory_account_teardown(
                user=cls.other_user, account=cls.other_account, user_profile=cls.other_user_profile
            )
        finally:
            super().tearDownClass()

    def report(self, user_profile: UserProfile, **query) -> LLMHostsReport:
        """The report of April 2026, as a user sees it."""
        fields = {"start": START, "end": END, **query}
        return build_llmhosts_report(user_profile, LLMHostsQuery(**fields))

    def row(self, report: LLMHostsReport, llmhost: LLMHost) -> LLMHostReportRow:
        """An LLMHost's row of a report."""
        for row in report.llmhosts:
            if row.llmhost_id == llmhost.pk:
                return row
        raise AssertionError(f"{llmhost.name} isn't in the report")

    def test_what_an_llmhost_did(self):
        """Its hours, from its events: the status before the range lasts into it."""
        row = self.row(self.report(self.user_profile), self.served)
        self.assertEqual(row.username, self.non_admin_user.username)
        self.assertEqual(row.compute, self.compute.name)
        self.assertEqual((row.launches, row.errors), (0, 1), "it was launched in March")
        self.assertEqual((row.hours_deployed, row.hours_serving), (42.0, 24.0))
        march = self.row(
            self.report(self.user_profile, start=at(1, month=3).date(), end=at(31, month=3).date()), self.served
        )
        self.assertEqual((march.launches, march.hours_deployed, march.hours_serving), (1, 24.0, 0.0))

    def test_an_llmhost_that_was_never_launched(self):
        row = self.row(self.report(self.user_profile), self.idle)
        self.assertEqual((row.status, row.gpus), ("inactive", 0))
        self.assertEqual((row.launches, row.errors, row.hours_deployed), (0, 0, 0.0))
        self.assertIsNone(row.uptime_hours)
        self.assertIsNone(row.estimated_cost)

    def test_a_deployed_llmhost(self):
        """What it costs now, all of its replicas'."""
        deployed_at = datetime.now(dt_timezone.utc) - timedelta(hours=2)
        hosts = LLMHost.objects.filter(pk=self.idle.pk)
        before = hosts.values("status", "deployed_at", "cost_per_hour", "replicas", "gpu_count").get()
        self.addCleanup(hosts.update, **before)
        hosts.update(status="active", deployed_at=deployed_at, cost_per_hour=Decimal("0.5"), replicas=2, gpu_count=1)
        report = self.report(self.non_admin_user_profile)
        self.assertEqual(report.totals.deployed, 0, "it isn't the non-admin's")
        report = self.report(self.user_profile)
        row = self.row(report, self.idle)
        self.assertEqual((row.gpus, row.cost_per_hour), (2, 1.0))
        assert row.estimated_cost is not None
        self.assertAlmostEqual(row.estimated_cost, 2.0, places=1)
        self.assertGreaterEqual(report.totals.active, 1)
        self.assertGreaterEqual(report.totals.cost_per_hour, 1.0)

    def test_what_the_nodes_cost(self):
        """The compute's charges of the range, by day, and an empty period for a day without any."""
        report = self.report(self.user_profile)
        self.assertEqual(len(report.periods), 30)
        computes = {compute.compute_id: compute for compute in report.computes}
        compute = computes[self.compute.pk]
        self.assertEqual((compute.hours_charged, compute.cost, compute.price_per_hour), (3, 4.5, 1.5))
        self.assertEqual(compute.llmhosts, 1)
        total = sum(period.cost for period in report.periods)
        self.assertAlmostEqual(total, report.totals.compute_cost)
        self.assertGreaterEqual(report.periods[0].cost, 4.5)

    def test_the_events(self):
        """The range's, newest first."""
        report = self.report(self.non_admin_user_profile)
        types = [event.event_type for event in report.events]
        self.assertEqual(types, ["destroyed", "error", "status_changed"])
        self.assertEqual(report.event_count, 3)
        self.assertLessEqual(len(report.events), MAX_EVENTS)
        self.assertEqual(report.events[0].name, self.served.name)

    def test_a_deleted_llmhosts_events(self):
        """Only a superuser sees them: they name no owner."""
        event = LLMHostEvent.objects.create(
            llmhost=None, llmhost_name=f"test_report_gone_{self.hash_suffix}", event_type="destroyed", status="inactive"
        )
        LLMHostEvent.objects.filter(pk=event.pk).update(created_at=at(10))
        self.addCleanup(LLMHostEvent.objects.filter(pk=event.pk).delete)
        ids = [found.event_id for found in self.report(self.user_profile).events]
        self.assertIn(event.pk, ids)
        ids = [found.event_id for found in self.report(self.non_admin_user_profile).events]
        self.assertNotIn(event.pk, ids)

    def test_who_sees_which_llmhosts(self):
        own = self.report(self.non_admin_user_profile)
        self.assertEqual(own.scope, "own")
        self.assertEqual([row.llmhost_id for row in own.llmhosts], [self.served.pk])
        self.assertEqual(own.computes, [])
        other = self.report(self.other_user_profile)
        self.assertEqual((other.llmhosts, other.events, other.event_count), ([], [], 0))

    def test_an_invalid_range(self):
        with self.assertRaises(UsageQueryError):
            self.report(self.user_profile, start=END, end=START)

    def test_the_api(self):
        url = reverse(f"{Names.namespace}:{Names.summary}")
        self.assertEqual(url, "/api/web/llmhost/reports/summary/")
        self.assertNotEqual(Client().get(url).status_code, HTTPStatus.OK)
        client = Client()
        client.force_login(self.non_admin_user)
        self.addCleanup(client.logout)
        response = client.get(url, {"start": "2026-04-01", "end": "2026-04-30", "granularity": "month"})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        report = LLMHostsReport.model_validate(response.json())
        self.assertEqual((len(report.periods), report.totals.llmhosts), (1, 1))
        response = client.get(url, {"granularity": "hour"})
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        response = client.get(url, {"start": "2026-04-30", "end": "2026-04-01"})
        self.assertEqual((response.status_code, response.json()["error"]), (HTTPStatus.BAD_REQUEST, INVALID_RANGE))
