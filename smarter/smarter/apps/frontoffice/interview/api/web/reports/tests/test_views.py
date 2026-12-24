"""Test the web console's Interview reports api: :mod:`smarter.apps.frontoffice.interview.api.web.reports.views`."""

from http import HTTPStatus

from django.test import Client
from django.urls import reverse

from smarter.apps.frontoffice.interview.api.web.reports.urls import (
    InterviewReportsApiWebReverseNames as Names,
)
from smarter.apps.frontoffice.interview.reports.tests.helpers import (
    InterviewReportsTestBase,
)


class TestInterviewReportsApi(InterviewReportsTestBase):
    """Test the report, the runs and the CSV over HTTP, and the refusals of a stranger and a bad query."""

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
