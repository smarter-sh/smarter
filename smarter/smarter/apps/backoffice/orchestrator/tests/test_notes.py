"""Test :mod:`smarter.apps.backoffice.orchestrator.notes`: what a thread says about who went to work, and when."""

from collections.abc import Sequence
from datetime import timedelta
from http import HTTPStatus

from django.test import Client
from django.urls import reverse
from django.utils import timezone

from smarter.apps.backoffice.orchestrator import notes, supervisor
from smarter.apps.backoffice.orchestrator.models import (
    OrchestrationRun,
    OrchestrationStep,
    Orchestrator,
    OrchestratorHarness,
)
from smarter.apps.backoffice.orchestrator.models.orchestrator import (
    OrchestrationStrategy,
)
from smarter.apps.backoffice.prompt.const import namespace
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.urls import PromptReverseNames
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    sent_at_of,
    with_sent_at,
)
from smarter.apps.core.account.tests.base_classes import TestAccountQueuedTasksMixin
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.prompting import new_session
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import assistant_message, content_text, user_message

from .base_classes import TestOrchestratorQueuedTasksMixin


class TestRunNotes(TestAccountMixin, TestAccountQueuedTasksMixin, TestOrchestratorQueuedTasksMixin):
    """A conversation that started a run, whose planner planned two steps."""

    orchestrator: Orchestrator
    llmclients: dict[str, LLMClient]
    harnesses: dict[str, OrchestratorHarness]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.orchestrator = Orchestrator.objects.create(
            name=f"test_notes_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            strategy=OrchestrationStrategy.SUPERVISOR,
        )
        cls.llmclients = {}
        cls.harnesses = {}
        for name, role in (("planner", "planner"), ("writer", "executor")):
            llmclient = LLMClient.objects.create(
                sharing="shared", name=f"notes_{name}_{cls.hash_suffix}", user_profile=cls.user_profile, deployed=False
            )
            cls.llmclients[name] = llmclient
            cls.harnesses[name] = OrchestratorHarness.objects.create(
                orchestrator=cls.orchestrator, llmclient=llmclient, role=role
            )

    @classmethod
    def tearDownClass(cls):
        try:
            cls.orchestrator.delete()
            LLMClient.objects.filter(pk__in=[llmclient.pk for llmclient in cls.llmclients.values()]).delete()
        finally:
            super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.prompt = self.session("writer")
        self.run_row = OrchestrationRun.objects.create(
            orchestrator=self.orchestrator, objective="Build it.", started_by=self.user_profile, prompt=self.prompt
        )
        OrchestrationRun.objects.filter(pk=self.run_row.pk).update(status="running")

    def session(self, name: str) -> Prompt:
        """A new chat session of an LLMClient's."""
        prompt = new_session(self.llmclients[name], "https://example.com/", "test")
        self.addCleanup(Prompt.objects.filter(pk=prompt.pk).delete)
        return prompt

    def planner_turn(self, sequence: int) -> None:
        """Record a turn of the planner's."""
        OrchestrationStep.objects.create(
            run=self.run_row, harness=self.harnesses["planner"], prompt=self.session("planner"), sequence=sequence
        )

    def plan(self, *titles: str) -> None:
        """Have the planner plan the writer's steps, and start those that may."""
        name = self.llmclients["writer"].name
        steps = [{"key": title, "title": title, "assistant": name, "message": "Do it."} for title in titles]
        supervisor.adopt_plan(self.run_row.pk, {"plan": steps}, [name])
        supervisor.start_steps(self.run_row.pk)

    def texts(self, messages: Sequence[SmarterThreadMessage]) -> list[str]:
        """The messages' texts."""
        return [content_text(content_of(message)) for message in messages]

    def test_names(self):
        """A name is written as people write it."""
        self.assertEqual(notes.spoken_name("app_builder_researcher"), "App Builder Researcher")
        self.assertEqual(notes.spoken_name("weather-helper"), "Weather Helper")
        self.assertEqual(notes.spoken_name("CourseAdvisor"), "Course Advisor")

    def test_step_text(self):
        """The title is a part of the sentence if it says what the LLMClient is doing."""
        doing = notes.step_text("app_builder_writer", "Writing the Secrets.")
        self.assertEqual(doing, "App Builder Writer is writing the Secrets.")
        command = notes.step_text("app_builder_writer", "Write the Secrets")
        self.assertEqual(command, "App Builder Writer is writing the Secrets.")
        other = notes.step_text("app_builder_writer", "Secrets for the clinic")
        self.assertEqual(other, "App Builder Writer is working on this: Secrets for the clinic")

    def test_notes_of_a_run(self):
        """The thread says who began, each time, and a planner that corrects its plan began once."""
        self.planner_turn(1)
        self.planner_turn(2)
        self.plan("Writing one", "Writing two")
        self.planner_turn(3)
        planner = notes.spoken_name(self.llmclients["planner"].name)
        writer = notes.spoken_name(self.llmclients["writer"].name)
        found = notes.run_notes(self.prompt.pk)
        expected = [
            f"{planner} is planning the work.",
            f"{writer} is writing one.",
            f"{writer} is writing two.",
            f"{planner} is reading the results.",
        ]
        self.assertEqual(self.texts(found), expected)
        for note in found:
            self.assertEqual(note.get(OpenAIMessageKeys.MESSAGE_ROLE_KEY), OpenAIMessageKeys.SMARTER_MESSAGE_KEY)
            self.assertEqual(note.get(OpenAIMessageKeys.SMARTER_SOURCE_KEY), notes.RUN_NOTE_SOURCE)
            self.assertIsNotNone(sent_at_of(note))

    def test_a_step_that_waits_has_no_note(self):
        """Only the steps that began are mentioned."""
        self.plan("Writing 1", "Writing 2", "Writing 3", "Writing 4")
        self.assertEqual(len(notes.run_notes(self.prompt.pk)), 3)

    def test_merged_by_time(self):
        """Each note is before the first message that is later, and a message without a time keeps its place."""
        self.planner_turn(1)
        now = timezone.now()
        old = user_message("From before Smarter kept the time")
        asked = with_sent_at(user_message("Build it"), now - timedelta(minutes=1))
        done = with_sent_at(assistant_message("It is done"), now + timedelta(minutes=1))
        merged = self.texts(notes.with_run_notes(self.prompt.pk, [old, asked, done]))
        note = self.texts(notes.run_notes(self.prompt.pk))[0]
        self.assertEqual(merged, ["From before Smarter kept the time", "Build it", note, "It is done"])
        last = notes.with_run_notes(self.prompt.pk, [asked])
        self.assertEqual(self.texts(last), ["Build it", note])

    def test_other_conversations(self):
        """A conversation that started no run is left as it is."""
        messages: list[SmarterThreadMessage] = [user_message("Hi")]
        self.assertIs(notes.with_run_notes(self.session("writer").pk, messages), messages)

    def test_the_chats_history(self):
        """The chat's configuration has the notes, so they are there after a reload."""
        self.planner_turn(1)
        client = Client()
        client.force_login(self.admin_user)
        llmclient = self.llmclients["writer"]
        url = reverse(
            f"{namespace}:{PromptReverseNames.config_by_hashed_id}", kwargs={"hashed_id": llmclient.hashed_id}
        )
        response = client.post(
            f"{url}?session_key={self.prompt.session_key}", data="{}", content_type="application/json"
        )
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
        history = response.json()["data"]["history"]["chat_history"]
        sources = [message.get(OpenAIMessageKeys.SMARTER_SOURCE_KEY) for message in history]
        self.assertIn(notes.RUN_NOTE_SOURCE, sources)
