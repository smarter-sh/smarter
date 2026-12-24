"""
Test :mod:`smarter.apps.frontoffice.interview.tasks.sessions`, the task that saves a chat session's Interview run.

The task is called directly, which runs it synchronously, in this process.
"""

import secrets

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.interview.models import Interview, InterviewSession
from smarter.apps.frontoffice.interview.tasks.sessions import save_interview_session
from smarter.apps.frontoffice.llmclient.models import LLMClient

from .helpers import interview_of


class TestSaveInterviewSession(TestAccountMixin):
    """A run is saved by its chat session: inserted once, then updated in place."""

    interview: Interview
    llmclient: LLMClient
    prompt: Prompt

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.interview = interview_of("survey.yaml")
        cls.interview.name = f"{cls.interview.name}_{cls.hash_suffix}"
        cls.interview.user_profile = cls.user_profile
        cls.interview.save()
        cls.llmclient = LLMClient.objects.create(
            name=f"test_save_interview_session_{cls.hash_suffix}", user_profile=cls.user_profile
        )
        cls.prompt = Prompt.objects.create(
            session_key=f"test_save_interview_session_{secrets.token_urlsafe(16)}",
            llmclient=cls.llmclient,
            user_profile=cls.user_profile,
            url="https://localhost:9357/test-save-interview-session",
            ip_address="192.1.1.1",
            user_agent="unittest",
        )

    @classmethod
    def tearDownClass(cls):
        cls.prompt.delete()
        cls.llmclient.delete()
        cls.interview.delete()
        super().tearDownClass()

    def test_a_run_is_inserted_then_updated(self):
        run = InterviewSession(prompt=self.prompt, interview=self.interview, attempt=1, current_step="first")
        save_interview_session(self.prompt.pk, self.interview.pk, run.state())
        saved = InterviewSession.objects.get(prompt=self.prompt)
        self.addCleanup(saved.delete)
        self.assertEqual(saved.current_step, "first")
        run.current_step = ""
        run.status = InterviewSession.Statuses.FINISHED
        run.values = {"name": "Ada"}
        save_interview_session(self.prompt.pk, self.interview.pk, run.state())
        self.assertEqual(InterviewSession.objects.filter(prompt=self.prompt).count(), 1)
        saved.refresh_from_db()
        self.assertEqual(saved.status, InterviewSession.Statuses.FINISHED)
        self.assertEqual(saved.values, {"name": "Ada"})
        self.assertTrue(saved.is_over)
