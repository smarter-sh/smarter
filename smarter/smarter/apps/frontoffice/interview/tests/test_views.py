"""
Test the Interview dashboard views: the React list page, its list, clone, delete and rename api, and the manifest page.

See :class:`smarter.lib.unittest.resource_views.ResourceViewsTestMixin`.
"""

from http import HTTPStatus

from smarter.apps.backoffice.api.web.session.views import flags, sidebar
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.interview.api.web.urls import InterviewApiWebReverseNames
from smarter.apps.frontoffice.interview.models import Interview
from smarter.apps.frontoffice.interview.tests.helpers import interview_of
from smarter.apps.frontoffice.interview.urls import InterviewReverseNames
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.unittest.resource_views import ResourceViewsTestMixin


class TestInterviewViews(ResourceViewsTestMixin, TestAccountMixin):
    """Test the Interview dashboard views."""

    model = Interview
    # pyright reads a ReverseNames class as a value of the ReverseNamesClass protocol, which it
    # can't match against the class's own attributes; mypy matches them.
    reverse_names = InterviewReverseNames  # pyright: ignore[reportAssignmentType]
    web_reverse_names = InterviewApiWebReverseNames  # pyright: ignore[reportAssignmentType]
    id_kwarg = "interview_id"
    resource_name_prefix = "test_interview_views"

    @classmethod
    def create_resource(cls, name: str) -> Interview:
        interview = interview_of("survey.yaml")
        interview.name = name
        interview.user_profile = cls.user_profile
        interview.save()
        return interview

    def test_web_api_paths(self):
        """Test that the list page's endpoints are in the web console's api."""
        self.assertEqual(self.web_url("listview_all"), "/api/web/interview/listview/")
        self.assertEqual(self.web_url("listview", ownership_filter="owned"), "/api/web/interview/listview/owned/")
        self.assertEqual(self.web_id_url("clone", 1, new_name="x"), "/api/web/interview/clone/1/x/")
        self.assertEqual(self.web_id_url("rename", 1, new_name="x"), "/api/web/interview/rename/1/x/")
        self.assertEqual(self.web_id_url("delete", 1), "/api/web/interview/delete/1/")

    def test_list_shows_mode_and_steps(self):
        """Test that each row of the list says the Interview's mode and how many steps it has."""
        data = self.post(self.web_url("listview", ownership_filter="owned") + "?invalidate_cache=true&page_size=100")
        rows = [item for item in data["objects"] if item["name"] == self.resource.name]
        self.assertEqual(len(rows), 1)
        interview = Interview.objects.get(pk=self.resource.pk)
        self.assertEqual(rows[0]["mode"], interview.mode)
        self.assertEqual(rows[0]["stepCount"], len(interview.steps))

    def test_delete_refused_while_an_llmclient_uses_it(self):
        """Test that an Interview that an LLMClient uses can't be deleted, and says which LLMClient uses it."""
        interview = self.throwaway("in_use")
        llmclient = LLMClient.objects.create(
            name=f"{interview.name}_client", user_profile=self.user_profile, interview=interview
        )
        self.addCleanup(llmclient.delete)
        response = self.client.post(self.web_id_url("delete", interview.pk))
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, response.content[:500])
        self.assertIn(llmclient.name, response.json()["error"])
        self.assertTrue(Interview.objects.filter(pk=interview.pk).exists())

    def test_sidebar_links_to_the_list(self):
        """Test that the session gives the console the Interview list's link, and its flag."""
        console_flags = flags(self.non_admin_user)
        self.assertTrue(console_flags.interview)
        links = sidebar(self.non_admin_user, console_flags)
        self.assertEqual(links.interviews, "/interview/")
