"""Test the credentials report, :mod:`smarter.apps.core.drf.reports.credentials`."""

from datetime import datetime, timedelta
from datetime import timezone as dt_timezone

from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.tests.base_classes import (
    TestProviderQueuedTasksMixin,
)
from smarter.apps.core.account.api.web.reports.contract import (
    CredentialRow,
    CredentialsReport,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.tests.account_reports_fixtures import (
    AccountReportsTestBase,
)
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.drf.reports.credentials import (
    STATUS_ORDER,
    build_credentials_report,
    credential_status,
)
from smarter.apps.core.secret.models import Secret
from smarter.lib import json

NOW = datetime(2026, 12, 1, 12, tzinfo=dt_timezone.utc)
"""The time of the reports."""


class TestCredentialsReport(AccountReportsTestBase, TestProviderQueuedTasksMixin):
    """
    Test which Secrets and API keys the credentials report shows to each user, and the status of each.

    The report helps a person to find credentials that need attention: those that have expired or soon will, that were
    never used, or that have been idle. These are listed first. An administrator sees the credentials of their accounts,
    and any other user their own. A Secret's value or a key's token is never included.

    :class:`~smarter.apps.core.account.tests.account_reports_fixtures.AccountReportsTestBase` provides a Secret, which
    the non-admin user owns, and an API key, which the staff user owns. The report is built for a fixed time,
    :data:`NOW`.
    """

    def report(self, user_profile: UserProfile) -> CredentialsReport:
        """Return the credentials report of a user, at the time :data:`NOW`."""
        return build_credentials_report(user_profile, NOW)

    def find(self, report: CredentialsReport, kind: str, credential_id: object) -> CredentialRow:
        """
        Return the row of one credential, and fail if the report doesn't have it.

        :param report: The report.
        :param kind: ``secret`` or ``apikey``.
        :param credential_id: The Secret's primary key, or the API key's ``key_id``.
        :returns: The row.
        """
        for row in report.credentials:
            if row.kind == kind and row.credential_id == str(credential_id):
                return row
        raise AssertionError(f"{kind} {credential_id} isn't in the report")

    def test_status(self):
        day = timedelta(days=1)
        recent = NOW - day
        self.assertEqual(credential_status(NOW, NOW, recent), "expired")
        self.assertEqual(credential_status(NOW, NOW - day, None, is_active=False), "expired")
        self.assertEqual(credential_status(NOW, NOW + 30 * day, recent, used_by=1), "expiring")
        self.assertEqual(credential_status(NOW, NOW + 31 * day, recent), "ok")
        self.assertEqual(credential_status(NOW, None, recent, is_active=False), "inactive")
        self.assertEqual(credential_status(NOW, None, None), "never_used")
        self.assertEqual(credential_status(NOW, None, NOW - 91 * day), "idle")
        self.assertEqual(credential_status(NOW, None, NOW - 90 * day), "ok")
        self.assertEqual(credential_status(NOW, None, None, used_by=2), "ok")

    def test_an_administrator_sees_their_accounts(self):
        report = self.report(self.staff_user_profile)
        self.assertEqual(report.scope, "account")
        secret = self.find(report, "secret", self.secret.pk)
        self.assertEqual((secret.name, secret.username), (self.secret.name, self.non_admin_user.username))
        self.assertEqual(secret.company_name, self.account.company_name)
        self.assertEqual((secret.used_by, secret.status), (0, "never_used"))
        api_key = self.find(report, "apikey", self.api_key.key_id)
        self.assertEqual((api_key.username, api_key.used_by), (self.staff_user.username, None))
        self.assertEqual({row.account_id for row in report.credentials}, {self.account.pk})

    def test_a_user_sees_their_own(self):
        report = self.report(self.non_admin_user_profile)
        self.assertEqual(report.scope, "own")
        self.assertEqual([row.credential_id for row in report.credentials], [str(self.secret.pk)])
        self.assertEqual((report.totals.secrets, report.totals.api_keys, report.totals.never_used), (1, 0, 1))
        self.assertEqual(self.report(self.other_user_profile).credentials, [])

    def test_a_secret_that_a_resource_uses(self):
        """A Secret that a Provider uses is counted as used, even if no read of it was recorded."""
        provider = Provider.objects.create(
            name=f"test_credentials_{self.hash_suffix}",
            user_profile=self.user_profile,
            base_url="https://api.example-llm.com/v1/",
            api_key=self.secret,
        )
        self.addCleanup(Provider.objects.filter(pk=provider.pk).delete)
        Secret.objects.filter(pk=self.secret.pk).update(last_accessed=None)
        row = self.find(self.report(self.user_profile), "secret", self.secret.pk)
        self.assertEqual((row.used_by, row.status, row.last_used_at), (1, "ok", None))

    def test_an_api_key(self):
        """An API key is idle, inactive or expiring according to its last use, its activation and its expiry."""
        keys = SmarterAuthToken.objects.filter(pk=self.api_key.pk)
        self.addCleanup(keys.update, expiry=None, last_used_at=None, is_active=True)
        keys.update(last_used_at=NOW - timedelta(days=100))
        row = self.find(self.report(self.staff_user_profile), "apikey", self.api_key.key_id)
        self.assertEqual((row.status, row.last_used_at), ("idle", NOW - timedelta(days=100)))
        keys.update(is_active=False)
        row = self.find(self.report(self.staff_user_profile), "apikey", self.api_key.key_id)
        self.assertEqual(row.status, "inactive")
        keys.update(expiry=NOW + timedelta(days=5))
        report = self.report(self.staff_user_profile)
        row = self.find(report, "apikey", self.api_key.key_id)
        self.assertEqual((row.status, row.expires_at), ("expiring", NOW + timedelta(days=5)))
        self.assertEqual(report.totals.expiring, 1)

    def test_the_worst_are_first(self):
        statuses = [STATUS_ORDER.index(row.status) for row in self.report(self.user_profile).credentials]
        self.assertEqual(statuses, sorted(statuses))

    def test_no_value_is_sent(self):
        """The report has neither a Secret's value nor any part of an API key's token."""
        text = json.dumps(self.report(self.user_profile).to_json())
        self.assertNotIn("not-a-real-secret", text)
        self.assertNotIn(self.api_key.digest, text)
        self.assertNotIn(f'"{self.api_key.token_key}', text)
        fields = set(CredentialRow.model_fields)
        self.assertFalse(fields & {"value", "encrypted_value", "digest", "token_key"})
