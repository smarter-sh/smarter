"""Test :mod:`smarter.apps.backoffice.dashboard.reports.progress`: a class's progress, and a student's."""

from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone
from unittest.mock import patch

from smarter.apps.backoffice.dashboard.reports import progress
from smarter.apps.backoffice.dashboard.reports.progress import (
    build_class_progress,
    build_student_progress,
    class_account,
    progress_range,
    progress_status,
)
from smarter.apps.core.account.api.web.reports.contract import (
    ClassProgressQuery,
    ClassProgressReport,
    ProgressCounts,
    StudentProgress,
    StudentProgressQuery,
    StudentProgressReport,
)
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.account.tests.account_reports_fixtures import (
    AccountReportsTestBase,
)
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.core.journal.models import SAMJournal
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.reports import entries
from smarter.lib.reports.entries import earliest_day
from smarter.lib.reports.periods import UsageQueryError, period_start, today_utc
from smarter.lib.unittest.base_classes import SmarterTestBase

COUNTS = tuple(ProgressCounts.model_fields)
"""The counts of a row, and of a report's totals."""


class TestHelpers(SmarterTestBase):
    """The helpers that need no user."""

    def test_progress_status(self):
        now = datetime(2026, 12, 11, 12, tzinfo=dt_timezone.utc)
        yesterday = now - timedelta(days=1)
        last_month = now - timedelta(days=30)
        self.assertEqual(progress_status(yesterday, False, True, now), "active")
        self.assertEqual(progress_status(now - timedelta(days=7), False, True, now), "active")
        self.assertEqual(progress_status(last_month, True, True, now), "inactive")
        self.assertEqual(progress_status(None, True, True, now), "inactive")
        self.assertEqual(progress_status(None, False, True, now), "not_started")
        self.assertEqual(progress_status(None, False, False, now), "unknown")

    def test_a_range_starts_no_earlier_than_the_journal(self):
        today = today_utc()
        earliest = earliest_day(today)
        start, end = progress_range(StudentProgressQuery(start=date(2001, 1, 1)), today)
        self.assertEqual((start, end), (earliest, today))
        with self.assertRaises(UsageQueryError):
            progress_range(StudentProgressQuery(start=date(2001, 1, 1), end=date(2001, 2, 1)), today)
        with self.assertRaises(UsageQueryError):
            progress_range(StudentProgressQuery(start=today, end=today - timedelta(days=1)), today)


class TestProgress(AccountReportsTestBase):
    """
    A class of the test account, whose journal is of the last days.

    Its students are :attr:`non_admin_user_profile`, who works, and :attr:`idle_profile`, who signed in but did
    nothing. Its staff user administers it, its inactive user may not sign in, and one more profile is a unit
    test's. The other account, with :attr:`other_user_profile`, is under it.

    The non-admin's entries, by how many days ago:

    - 0: a prompt to an LLMClient (200); the cli's entry, and a guardrail's, of the same prompt;
    - 2: an LLMClient's manifest applied (200), and one refused (400); a prompt to a Proxy refused (429);
    - 3: an LLMClient deployed (200), and an unknown one described (404); a prompt that failed (500);
    - 40: their first prompt (200).

    In the last 30 days, these are 8 requests on 3 days: 3 prompts, 1 manifest applied, 2 rejected, and 2 of the
    platform's errors.
    """

    idle_user: User
    idle_profile: UserProfile
    test_user: User
    test_profile: UserProfile
    llmclient: LLMClient
    now: datetime

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # the start of the day, so that no entry's day depends on when the tests run.
        cls.now = datetime.combine(today_utc(), datetime.min.time(), tzinfo=dt_timezone.utc)
        cls.idle_user, _, cls.idle_profile = mortal_user_factory(account=cls.account)
        cls.test_user, _, cls.test_profile = mortal_user_factory(account=cls.account)
        members = [
            cls.user_profile,
            cls.staff_user_profile,
            cls.inactive_user_profile,
            cls.non_admin_user_profile,
            cls.idle_profile,
            cls.other_user_profile,
        ]
        # the fixtures' profiles are unit tests', which the report leaves out.
        UserProfile.objects.filter(pk__in=[profile.pk for profile in members]).update(is_test=False)
        cls.llmclient = LLMClient.objects.create(
            name=f"test_progress_{cls.hash_suffix}", user_profile=cls.non_admin_user_profile
        )
        cls.other_account.parent = cls.account
        cls.other_account.save()
        student = cls.non_admin_user
        cls.journal(student, "LLMClient", "prompt", 200, 0)
        cls.journal(student, "Prompt", "prompt", 200, 0)
        cls.journal(student, "Guardrail", "prompt", 200, 0)
        cls.journal(student, "LLMClient", "apply", 200, 2)
        cls.journal(student, "LLMClient", "apply", 400, 2)
        cls.journal(student, "Proxy", "passthrough", 429, 2)
        cls.journal(student, "LLMClient", "deploy", 200, 3)
        cls.journal(student, "LLMClient", "describe", 404, 3)
        cls.journal(student, "LLMClient", "prompt", 500, 3)
        cls.journal(student, "LLMClient", "get", 200, 3)
        cls.journal(student, "LLMClient", "prompt", 200, 40)
        cls.journal(cls.other_user, "LLMClient", "prompt", 200, 10)

    @classmethod
    def tearDownClass(cls):
        try:
            users = [cls.non_admin_user, cls.other_user]
            SAMJournal.objects.filter(user__in=users).delete()
            LLMClient.objects.filter(pk=cls.llmclient.pk).delete()
            Account.objects.filter(pk=cls.other_account.pk).update(parent=None)
            factory_account_teardown(user=cls.idle_user, account=None, user_profile=cls.idle_profile)
            factory_account_teardown(user=cls.test_user, account=None, user_profile=cls.test_profile)
        finally:
            super().tearDownClass()

    def setUp(self):
        super().setUp()
        patcher = patch.object(progress, "switch_is_active", return_value=True)
        self.switch = patcher.start()
        self.addCleanup(patcher.stop)

    @classmethod
    def journal(cls, user: User, thing: str, command: str, status_code: int, days_ago: int) -> SAMJournal:
        """Journal a user's request, at the start of a day."""
        entry = SAMJournal.objects.create_entry(
            user=user, thing=thing, command=command, request={}, response={}, status_code=status_code
        )
        SAMJournal.objects.filter(pk=entry.pk).update(created_at=cls.now - timedelta(days=days_ago))
        return entry

    def class_report(self, viewer: UserProfile, **query) -> ClassProgressReport:
        """The progress of the test account's class, as a user sees it."""
        return build_class_progress(viewer, self.account, ClassProgressQuery(**query))

    def student_report(self, profile: UserProfile, **query) -> StudentProgressReport:
        """A student's progress, as the account's administrator sees it."""
        return build_student_progress(self.staff_user_profile, profile, StudentProgressQuery(**query))

    def row_of(self, report: ClassProgressReport, profile: UserProfile) -> StudentProgress:
        """The report's row of a student."""
        rows = [student for student in report.students if student.user_profile_id == profile.pk]
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_the_students_of_a_class(self):
        """The active users who don't administer it, those who haven't started first."""
        report = self.class_report(self.staff_user_profile)
        ids = [student.user_profile_id for student in report.students]
        self.assertEqual(ids, [self.idle_profile.pk, self.non_admin_user_profile.pk])
        self.assertEqual([student.status for student in report.students], ["not_started", "active"])
        self.assertEqual(report.scope, "account")
        self.assertEqual(report.account_id, self.account.pk)

    def test_including_administrators(self):
        report = self.class_report(self.staff_user_profile, include_administrators=True)
        ids = {student.user_profile_id for student in report.students}
        self.assertIn(self.staff_user_profile.pk, ids)
        self.assertNotIn(self.inactive_user_profile.pk, ids)
        self.assertNotIn(self.test_profile.pk, ids)
        self.assertTrue(self.row_of(report, self.staff_user_profile).is_account_admin)

    def test_a_students_row(self):
        """The counts are the range's; the first prompt is of any day."""
        row = self.row_of(self.class_report(self.staff_user_profile), self.non_admin_user_profile)
        self.assertEqual(row.requests, 8)
        self.assertEqual(row.prompts, 3)
        self.assertEqual(row.manifests_applied, 1)
        self.assertEqual(row.rejected, 2)
        self.assertEqual(row.platform_errors, 2)
        self.assertEqual(row.days_active, 3)
        self.assertEqual(row.first_prompt, self.now - timedelta(days=40))
        self.assertEqual(row.last_active, self.now)
        self.assertEqual(row.llmclients, 1)
        self.assertEqual(row.llmclients_deployed, 0)
        self.assertEqual(row.email, self.non_admin_user.email)
        self.assertFalse(row.in_other_accounts)

    def test_cost_is_the_ranges(self):
        """The student's charges of the range, aggregated or not."""
        query = {"start": date(2026, 11, 1), "end": date(2026, 11, 30)}
        with patch.object(entries, "earliest_day", return_value=date(2026, 1, 1)):
            report = self.class_report(self.staff_user_profile, **query)
        self.assertAlmostEqual(self.row_of(report, self.non_admin_user_profile).cost, 0.45)
        self.assertAlmostEqual(report.totals.cost, 0.45)

    def test_the_class_foots(self):
        """The rows, and the periods, add up to the totals."""
        for granularity in ("day", "week"):
            report = self.class_report(self.user_profile, include_children=True, granularity=granularity)
            for name in COUNTS:
                total = getattr(report.totals, name)
                self.assertEqual(sum(getattr(row, name) for row in report.students), total, name)
                self.assertEqual(sum(getattr(period, name) for period in report.periods), total, (granularity, name))
            statuses = report.totals.not_started + report.totals.active + report.totals.inactive
            self.assertEqual(statuses + report.totals.unknown, report.totals.students)

    def test_totals(self):
        totals = self.class_report(self.staff_user_profile).totals
        self.assertEqual(totals.students, 2)
        self.assertEqual((totals.not_started, totals.active), (1, 1))
        self.assertEqual((totals.prompted, totals.built, totals.deployed), (1, 1, 0))

    def test_a_deployed_llmclient(self):
        LLMClient.objects.filter(pk=self.llmclient.pk).update(deployed=True)
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).update, deployed=False)
        report = self.class_report(self.staff_user_profile)
        self.assertEqual(report.totals.deployed, 1)
        self.assertEqual(report.totals.llmclients_deployed, 1)

    def test_periods(self):
        report = self.class_report(self.staff_user_profile)
        self.assertEqual(len(report.periods), 30)
        self.assertEqual(report.periods[-1].start, today_utc())
        self.assertEqual(report.periods[-1].active_students, 1)
        self.assertEqual(report.periods[-2].active_students, 0)
        weekly = self.class_report(self.staff_user_profile, granularity="week")
        self.assertEqual(weekly.periods[-1].start, period_start("week", today_utc()))
        self.assertEqual(len(weekly.periods), 12)

    def test_the_accounts_under_it(self):
        """A superuser may include them; an administrator doesn't see them."""
        report = self.class_report(self.user_profile, include_children=True)
        self.assertEqual(report.child_accounts, 1)
        row = self.row_of(report, self.other_user_profile)
        self.assertEqual(row.company_name, self.other_account.company_name)
        self.assertEqual(row.status, "inactive")
        without = self.class_report(self.user_profile)
        self.assertEqual(without.child_accounts, 1)
        self.assertNotIn(self.other_user_profile.pk, [student.user_profile_id for student in without.students])
        staff = self.class_report(self.staff_user_profile, include_children=True)
        self.assertEqual(staff.child_accounts, 0)
        self.assertNotIn(self.other_user_profile.pk, [student.user_profile_id for student in staff.students])

    def test_a_student_of_two_accounts(self):
        """They have a row in each, marked, and count once in the totals."""
        second = UserProfile.objects.create(
            name=self.non_admin_user.username, user=self.non_admin_user, account=self.other_account
        )
        self.addCleanup(UserProfile.objects.filter(pk=second.pk).delete)
        report = self.class_report(self.user_profile, include_children=True)
        first_row = self.row_of(report, self.non_admin_user_profile)
        second_row = self.row_of(report, second)
        self.assertTrue(first_row.in_other_accounts)
        self.assertTrue(second_row.in_other_accounts)
        self.assertEqual(second_row.requests, first_row.requests)
        self.assertEqual(second_row.llmclients, 0)
        self.assertEqual(report.totals.students, 3)
        self.assertEqual(report.totals.requests, 9)
        self.assertEqual(report.totals.built, 1)

    def test_a_student_sees_only_themselves(self):
        """No classmate, in the rows, the totals or the periods."""
        report = self.class_report(self.non_admin_user_profile, include_administrators=True, include_children=True)
        self.assertEqual(report.scope, "own")
        self.assertEqual([student.user_profile_id for student in report.students], [self.non_admin_user_profile.pk])
        self.assertEqual(report.totals.students, 1)
        self.assertEqual(report.child_accounts, 0)
        idle = self.class_report(self.idle_profile)
        self.assertEqual(idle.totals.requests, 0)
        self.assertEqual(sum(period.active_students for period in idle.periods), 0)

    def test_which_class_a_user_may_see(self):
        self.assertEqual(class_account(self.user_profile, self.other_account.pk), self.other_account)
        self.assertEqual(class_account(self.staff_user_profile, None), self.account)
        self.assertEqual(class_account(self.staff_user_profile, self.account.pk), self.account)
        self.assertIsNone(class_account(self.staff_user_profile, self.other_account.pk))
        self.assertIsNone(class_account(self.non_admin_user_profile, self.other_account.pk))

    def test_without_the_journal(self):
        """A student of whom nothing is recorded isn't reported as not started."""
        self.switch.return_value = False
        report = self.class_report(self.staff_user_profile)
        self.assertFalse(report.journal_enabled)
        self.assertEqual(self.row_of(report, self.idle_profile).status, "unknown")
        self.assertEqual(report.totals.unknown, 1)
        self.assertEqual(report.totals.not_started, 0)

    def test_a_students_progress(self):
        report = self.student_report(self.non_admin_user_profile)
        self.assertEqual(report.student.requests, 8)
        for name in COUNTS:
            total = getattr(report.student, name)
            self.assertEqual(sum(getattr(period, name) for period in report.periods), total, name)
        failed = sum(failure.requests for failure in report.failures)
        self.assertEqual(failed, report.student.rejected + report.student.platform_errors)
        kinds = {(failure.thing, failure.command, failure.status_code) for failure in report.failures}
        self.assertIn(("Proxy", "passthrough", 429), kinds)
        names = {resource.name for resource in report.resources}
        self.assertIn(self.llmclient.name, names)

    def test_milestones(self):
        report = self.student_report(self.non_admin_user_profile)
        reached = {item.milestone: item.reached_at for item in report.milestones}
        self.assertEqual(
            list(reached),
            ["joined", "first_request", "first_manifest", "first_prompt", "first_llmclient", "first_deployment"],
        )
        self.assertEqual(reached["first_request"], self.now - timedelta(days=40))
        self.assertEqual(reached["first_manifest"], self.now - timedelta(days=2))
        self.assertEqual(reached["first_deployment"], self.now - timedelta(days=3))
        self.assertIsNotNone(reached["first_llmclient"])
        idle = self.student_report(self.idle_profile)
        self.assertEqual([item.milestone for item in idle.milestones if item.reached], ["joined"])

    def test_a_deployment_that_was_not_journaled(self):
        """It is reached, without a time."""
        llmclient = LLMClient.objects.create(name=f"test_idle_{self.hash_suffix}", user_profile=self.idle_profile)
        self.addCleanup(LLMClient.objects.filter(pk=llmclient.pk).delete)
        LLMClient.objects.filter(pk=llmclient.pk).update(deployed=True)
        report = self.student_report(self.idle_profile)
        self.assertEqual(report.student.status, "inactive")
        deployment = report.milestones[-1]
        self.assertTrue(deployment.reached)
        self.assertIsNone(deployment.reached_at)
