"""
Test the API of the user menu's Download My Data item, :mod:`smarter.apps.core.account.api.web.data_export`.

The Celery task is patched, so no export runs: the views start one, refuse one, and report its progress.
"""

from http import HTTPStatus

from django.test import Client
from django.urls import reverse

from smarter.apps.core.account.api.web.urls import AccountApiWebReverseNames
from smarter.apps.core.account.data_export.export import DATA_EXPORTS_PER_DAY
from smarter.apps.core.account.models import DataExport, DataExportStatus
from smarter.apps.core.account.tests.base_classes import TestAccountQueuedTasksMixin
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.lib import json


class TestDataExportViews(TestAccountMixin, TestAccountQueuedTasksMixin):
    """
    Test that the console's dialog can start a data export and follow its progress.

    A second request while an export is queued returns the same export, a user who has used the day's exports is
    refused, and another user's export isn't found. The non-admin user is signed in, and
    :class:`~smarter.apps.core.account.tests.base_classes.TestAccountQueuedTasksMixin` replaces the Celery task.
    """

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.non_admin_user)
        self.addCleanup(lambda: DataExport.objects.filter(user__in=[self.non_admin_user, self.admin_user]).delete())
        self.url = reverse(f"{AccountApiWebReverseNames.namespace}:{AccountApiWebReverseNames.data_export}")

    def detail_url(self, export_id: int) -> str:
        name = f"{AccountApiWebReverseNames.namespace}:{AccountApiWebReverseNames.data_export_detail}"
        return reverse(name, kwargs={"export_id": export_id})

    def test_url(self):
        """The endpoints are under the console's account API."""
        self.assertEqual(self.url, "/api/web/account/data-export/")
        self.assertEqual(self.detail_url(3), "/api/web/account/data-export/3/")

    def test_overview(self):
        """The overview has the address that receives the link, and the number of exports per day."""
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        body = json.loads(response.content)
        self.assertEqual(body["email"], self.non_admin_user.email)
        self.assertEqual(body["linkHours"], 1)
        self.assertEqual(body["exportsPerDay"], DATA_EXPORTS_PER_DAY)
        self.assertIsNone(body["latest"])

    def test_start_and_poll(self):
        """POST starts an export (202), a second POST returns it (200), and its detail reports its progress."""
        task = self.account_tasks["create_data_export"]
        response = self.client.post(self.url)
        again = self.client.post(self.url)
        self.assertEqual(response.status_code, HTTPStatus.ACCEPTED)
        self.assertEqual(again.status_code, HTTPStatus.OK)
        started = json.loads(response.content)
        self.assertEqual(started["status"], "queued")
        self.assertEqual(json.loads(again.content)["id"], started["id"])
        task.delay.assert_called_once_with(started["id"])

        progress = self.client.get(self.detail_url(started["id"]))
        self.assertEqual(progress.status_code, HTTPStatus.OK)
        self.assertEqual(json.loads(progress.content)["step"], "queued")

    def test_refused(self):
        """POST answers 429, with the reason, once the day's exports are used up."""
        for _ in range(DATA_EXPORTS_PER_DAY):
            DataExport.objects.create(user=self.non_admin_user, status=DataExportStatus.SUCCEEDED)
        task = self.account_tasks["create_data_export"]
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, HTTPStatus.TOO_MANY_REQUESTS)
        self.assertIn("error", json.loads(response.content))
        task.delay.assert_not_called()

    def test_another_users_export_is_not_found(self):
        """A user can't see another user's export."""
        export = DataExport.objects.create(user=self.admin_user)
        response = self.client.get(self.detail_url(export.pk))
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_anonymous(self):
        """An anonymous visitor doesn't get the overview."""
        response = Client().get(self.url)
        self.assertNotEqual(response.status_code, HTTPStatus.OK)
