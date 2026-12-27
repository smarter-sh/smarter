"""Test :mod:`smarter.apps.frontoffice.appbuilder.projects`, and that each project is private to its owner."""

import datetime
from unittest.mock import patch

from django.utils import timezone

from smarter.apps.backoffice.prompt.models import Prompt, PromptMessage
from smarter.apps.frontoffice.appbuilder import projects
from smarter.apps.frontoffice.appbuilder.admin import AppProjectAdmin
from smarter.apps.frontoffice.appbuilder.assistant.context import (
    EXPLAIN_GIT,
    GIT_IS_KNOWN,
    ProjectContext,
)
from smarter.apps.frontoffice.appbuilder.const import GIT_REMINDER_DAYS
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject, AppRecord
from smarter.apps.frontoffice.llmclient.models import LLMClientRequests
from smarter.lib.django.models import TimestampedModel
from smarter.lib.openai.messages import user_message

from .base_classes import CHAT_URL, TestAppProjectBase


class TestProjects(TestAppProjectBase):
    """
    Test finding, creating, opening and deleting projects.

    A project and its conversation are private, so a superuser of the same account cannot find another user's project,
    and Django's admin leaves out its name. Deleting a conversation deletes every copy of its messages, and leaves other
    sessions alone. The tests also prove that a project keeps one permanent session, even if two browser tabs open it at
    once, that the project with the latest activity comes first, and that App Builder explains git unless the user
    created another app recently.

    The tests call the functions of :mod:`smarter.apps.frontoffice.appbuilder.projects` directly, with projects of the
    ordinary user.
    """

    def test_a_project_belongs_to_one_person(self):
        """The account's admin, a superuser, doesn't find an ordinary user's project."""
        project = self.new_project()
        self.assertIn(project, projects.projects_of(self.non_admin_user))
        self.assertNotIn(project, projects.projects_of(self.admin_user))
        self.assertEqual(projects.project_of(self.non_admin_user, project.hashed_id), project)
        self.assertIsNone(projects.project_of(self.admin_user, project.hashed_id))
        self.assertIsNone(projects.project_of(self.non_admin_user, "not-an-id"))

    def test_git_is_explained_unless_the_person_made_another_app_lately(self):
        """A person's first app explains git, a second one doesn't, and one made long after the others does again."""
        first = self.new_project("First")
        self.assertTrue(projects.explains_git(first))
        self.assertIn(EXPLAIN_GIT, ProjectContext.from_project(first, 0).instructions())
        second = self.new_project("Second")
        self.assertFalse(projects.explains_git(second))
        self.assertIn(GIT_IS_KNOWN, ProjectContext.from_project(second, 0).instructions())
        long_ago = timezone.now() - datetime.timedelta(days=GIT_REMINDER_DAYS + 1)
        AppProject.objects.filter(pk=first.pk).update(created_at=long_ago)
        self.assertTrue(projects.explains_git(second))

    def test_the_app_that_was_worked_on_last_is_first(self):
        """A message counts, although it changes nothing in the project itself."""
        older = self.new_project("Older")
        newer = self.new_project("Newer")
        mine = projects.projects_of(self.non_admin_user)
        self.assertEqual(list(mine), [newer, older])
        assert older.prompt is not None
        message = PromptMessage.objects.create(prompt=older.prompt, sequence=0, role="user", message=user_message("Hi"))
        found = list(mine.all())
        self.assertEqual(found, [older, newer])
        self.assertEqual(projects.worked_on_at(found[0]), message.created_at)
        self.assertEqual(projects.worked_on_at(found[1]), found[1].updated_at)

    def test_a_project_without_a_name_gets_one(self):
        project = projects.create_project(self.non_admin_user_profile, "  ")
        self.addCleanup(project.delete)
        self.assertEqual(project.name, "Untitled app")
        self.assertIsNone(project.prompt)

    def test_a_project_keeps_one_permanent_session(self):
        project = self.new_project()
        session = project.prompt
        assert session is not None
        self.assertTrue(session.is_permanent)
        self.assertEqual(projects.open_session(project, self.llmclient, CHAT_URL), session)
        # another tab, which read the project before it had a session.
        stale = AppProject.objects.get(pk=project.pk)
        stale.prompt = None
        self.assertEqual(projects.open_session(stale, self.llmclient, CHAT_URL), session)

    def test_a_project_outlives_its_session(self):
        project = self.new_project()
        assert project.prompt is not None
        project.prompt.delete()
        self.assertIsNone(AppProject.objects.get(pk=project.pk).prompt)

    def test_deleting_a_project_deletes_everything_of_it(self):
        project = self.new_project()
        assert project.prompt is not None
        project_id, session_id = project.pk, project.prompt.pk
        AppFile.objects.create(project=project, path="a.md", written_at=timezone.now())
        AppRecord.objects.create(project=project, key="1", kind=AppRecord.Kind.DECISION, text="x")
        projects.delete_project(project)
        self.assertFalse(AppProject.objects.filter(pk=project_id).exists())
        self.assertFalse(Prompt.objects.filter(pk=session_id).exists())
        self.assertFalse(AppFile.objects.filter(project_id=project_id).exists())
        self.assertFalse(AppRecord.objects.filter(project_id=project_id).exists())

    def test_forgetting_the_conversation_deletes_every_copy(self):
        """No table keeps the messages, and another session's are left alone."""
        project = self.new_project()
        session = project.prompt
        assert session is not None
        for key in (session.session_key, "another-session"):
            row = LLMClientRequests.objects.create(llmclient=self.llmclient, request={"m": "hi"}, session_key=key)
            self.addCleanup(LLMClientRequests.objects.filter(pk=row.pk).delete)
        AppRecord.objects.create(project=project, key="1", kind=AppRecord.Kind.DECISION, text="x")
        AppRecord.objects.create(project=project, key="2", kind=AppRecord.Kind.NOTE, text="Ask about Sundays.")
        before = projects.worked_on_at(project)
        projects.forget_session(project)
        self.assertGreater(projects.worked_on_at(project), before)
        self.assertFalse(Prompt.objects.filter(session_key=session.session_key).exists())
        self.assertFalse(LLMClientRequests.objects.filter(session_key=session.session_key).exists())
        self.assertTrue(LLMClientRequests.objects.filter(session_key="another-session").exists())
        # App Builder's notes are of the conversation, and the decision is of the app.
        kept = AppRecord.objects.filter(project=project).values_list("kind", flat=True)
        self.assertEqual(list(kept), [AppRecord.Kind.DECISION])
        # a second click has nothing left to delete.
        projects.forget_session(project)
        self.assertIsNone(AppProject.objects.get(pk=project.pk).prompt)

    def test_a_new_project_has_no_session_to_delete(self):
        project = projects.create_project(self.non_admin_user_profile)
        projects.delete_project(project)
        self.assertIsNone(project.pk)

    def test_app_builder_llmclient(self):
        """App Builder's LLMClient is the Smarter admin's of that name, and nobody else's."""
        with patch.object(projects, "APP_BUILDER_LLMCLIENT_NAME", self.llmclient.name):
            self.assertIsNone(projects.app_builder_llmclient())
            with patch.object(projects, "smarter_cached_objects") as cached:
                cached.smarter_admin_user_profile = self.user_profile
                self.assertEqual(projects.app_builder_llmclient(), self.llmclient)

    def test_names_of_rows_say_nothing_private(self):
        project = self.new_project("A secret merger")
        file = AppFile(project=project, path="docs/merger.md")
        record = AppRecord(project=project, key="3f2a91bc", text="Buy the rival.")
        rows: list[TimestampedModel] = [project, file, record]
        for row in rows:
            with self.subTest(model=type(row).__name__):
                self.assertNotIn("merger", str(row))
                self.assertNotIn("rival", str(row))

    def test_admin_lists_projects_for_a_superuser_only(self):
        from django.contrib.admin import site  # pylint: disable=import-outside-toplevel

        project = self.new_project()
        model_admin = AppProjectAdmin(AppProject, site)
        self.assertNotIn("name", list(model_admin.fields or []))
        for user, expected in ((self.admin_user, True), (self.non_admin_user, False)):
            request = self.create_generic_request()
            request.user = user
            with self.subTest(superuser=expected):
                self.assertEqual(model_admin.get_queryset(request).filter(pk=project.pk).exists(), expected)
