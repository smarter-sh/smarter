"""Test the events of App Builder's page: which signals produce one, what it contains, and who may receive it."""

import asyncio
from http import HTTPStatus
from typing import Any
from unittest.mock import patch

from django.db import transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from smarter.apps.backoffice.harness.signals import llm_tool_requested
from smarter.apps.backoffice.orchestrator import signals as orchestrator_signals
from smarter.apps.backoffice.orchestrator import supervisor
from smarter.apps.backoffice.orchestrator.plan import (
    OrchestrationPlan,
    OrchestrationPlanStep,
)
from smarter.apps.backoffice.prompt import turns
from smarter.apps.frontoffice.appbuilder import signals
from smarter.apps.frontoffice.appbuilder.api.web.urls import (
    AppBuilderApiWebReverseNames as Names,
)
from smarter.apps.frontoffice.appbuilder.assistant import tools
from smarter.apps.frontoffice.appbuilder.live import receivers
from smarter.apps.frontoffice.appbuilder.live.contract import AppEvent, project_events
from smarter.apps.frontoffice.appbuilder.models import AppFile
from smarter.apps.frontoffice.appbuilder.tasks import projects as tasks
from smarter.lib.django.http import event_stream

from .base_classes import TestAppBuilderTeamBase, TestAppProjectBase

PATH = "src/frontoffice/llm-clients/private-name.yaml"


class EventsMixin:
    """
    Collect the events that a test publishes, in place of Redis.

    Call :meth:`collect` once the fixtures exist, because creating them publishes events too. It patches the function
    that publishes an event, and adds each event to :attr:`published`. :meth:`events` returns the kind and status of
    each event of one project, and clears the list.

    Publishing an event that contains the word ``private`` fails the test. The tests use this word in names, paths and
    errors, to prove that events reveal nothing that a user wrote.
    """

    published: list[tuple[str, AppEvent]]

    def collect(self) -> None:
        """Start with none."""
        self.published = []

        def publish(topic: str, data: str) -> bool:
            assert "private" not in data
            self.published.append((topic, AppEvent.model_validate_json(data)))
            return True

        patcher = patch.object(project_events, "publish", side_effect=publish)
        patcher.start()
        self.addCleanup(patcher.stop)  # type: ignore[attr-defined]

    def events(self, project_id: int) -> list[tuple[str, str]]:
        """The kind and the status of each event of a project, and forget them."""
        found: list[tuple[str, str]] = [
            (event.kind, event.status) for topic, event in self.published if topic == str(project_id)
        ]
        self.published.clear()
        return found


class TestAppEvents(EventsMixin, TestAppProjectBase):
    """
    Test which of App Builder's signals reach the page as events, and when.

    The page requests data again when an event arrives, so an event is published only after the transaction commits, and
    a transaction that is rolled back publishes none. Each event carries a kind, a status and at most a file's id,
    whatever else the signal contains. A change to an LLMClient reaches the projects that have its manifest. App
    Builder's own messages are announced, and the user's prompts are not.

    :meth:`setUp` creates a project, and then starts to collect its events with :class:`EventsMixin`.
    """

    def setUp(self):
        super().setUp()
        self.project = self.new_project()
        self.collect()

    def test_the_listed_signals_become_events(self):
        """Each sends its event, and none of what else the signal carries."""
        arguments: dict[str, Any] = {
            "path": "private", "name": "private", "kind": "private", "command": "private", "error": "private",
            "pack_id": "private", "operation_id": "private", "prompt_id": 1, "secret_id": 1, "file_id": 7, "count": 1,
            "received": 1, "sent": 1, "size_bytes": 1, "is_new": True, "will_retry": False, "project": self.project,
        }  # fmt: skip
        for signal, kind, status in receivers.ANNOUNCEMENTS:
            with self.subTest(kind=kind, status=status):
                self.published.clear()
                signal.send(sender=self.__class__, project_id=self.project.pk, **arguments)
                self.assertIn((kind, status), self.events(self.project.pk))

    def test_an_event_waits_for_the_commit(self):
        """The page never reads the project before what the event says is saved, nor hears of what was undone."""
        with transaction.atomic():
            signals.app_record_saved.send(sender=self.__class__, project_id=self.project.pk, kind="decision")
            self.assertEqual(self.published, [])
        self.assertEqual(self.events(self.project.pk), [("records", "changed")])
        with self.assertRaises(RuntimeError), transaction.atomic():
            signals.app_record_saved.send(sender=self.__class__, project_id=self.project.pk, kind="decision")
            raise RuntimeError()
        self.assertEqual(self.published, [])

    def test_a_manifest_that_was_applied(self):
        """What became of it is announced once it is saved, with its file's id."""
        for error, status in (("", "succeeded"), ("private", "failed")):
            self.published.clear()
            tasks.save_app_apply(
                self.project.pk, PATH, "text", "2026-12-25T00:00:00+00:00", "Guardrail", "private", error
            )
            file = AppFile.objects.get(project=self.project, path=PATH)
            event = [event for _, event in self.published if event.kind == "manifest"][0]
            self.assertEqual((event.status, event.file_id), (status, file.pk))

    def test_a_resource_of_the_app_changes(self):
        """Saving an LLMClient, e.g. while it is deployed, reaches the apps whose manifest it has, and no other."""
        self.llmclient.save()
        self.assertEqual(self.published, [])
        owner = self.project.user_profile
        self.llmclient.user_profile = owner
        self.addCleanup(setattr, self.llmclient, "user_profile", self.user_profile)
        AppFile.objects.create(
            project=self.project,
            path=PATH,
            kind="LLMClient",
            name=self.llmclient.name,
            written_at=timezone.now(),
        )
        receivers.resource_saved(sender=type(self.llmclient), instance=self.llmclient)
        self.assertEqual(self.events(self.project.pk), [("architecture", "changed")])

    def test_app_builder_writes_by_itself(self):
        session = self.project.prompt
        assert session is not None
        with turns.answering(session.pk, "team"):
            self.assertEqual(self.events(self.project.pk), [("chat", "started")])
        self.assertEqual(self.events(self.project.pk), [("chat", "succeeded")])
        # a person's own prompt is no news to them.
        with turns.answering(session.pk):
            self.assertEqual(self.published, [])


class TestTeamEvents(EventsMixin, TestAppBuilderTeamBase):
    """
    Test the events with which the page follows App Builder's team while it works.

    A change to the run or its plan produces a ``team`` event. A member's tool call produces an ``activity`` event that
    names the member and the category of work, such as ``writing``, and leaves out the tool's name and arguments. The
    runs of other Orchestrators and App Builder's own tool calls produce no event.

    No worker executes the run. The tests save the plan and send the Orchestrator's signals themselves.
    """

    def test_a_run_and_its_plan(self):
        run = self.started()
        self.collect()
        plan = OrchestrationPlan(
            steps=[OrchestrationPlanStep(key="1", title="private", llmclient="app_builder_writer", message="private")]
        )
        supervisor.save_plan(run, plan)
        self.assertEqual(self.events(self.project.pk), [("team", "changed")])
        orchestrator_signals.orchestration_run_waiting.send(sender=self.__class__, run=run)
        self.assertEqual(self.events(self.project.pk), [("team", "changed")])
        # another Orchestrator's run, which no conversation started.
        run.prompt = None
        orchestrator_signals.orchestration_plan_changed.send(sender=self.__class__, run=run)
        self.assertEqual(self.published, [])

    def test_what_a_member_does(self):
        """A tool call says who, and what kind of work, without the tool's arguments."""
        step = self.step_of(self.started())
        step.status = step.StepStatus.RUNNING
        step.save()
        self.collect()
        for name, activity in ((tools.WRITE_MANIFEST, "writing"), ("private_tool", "working")):
            tool_call = {"function": {"name": name, "arguments": "private"}}
            llm_tool_requested.send(sender=self.setUp, prompt=step.prompt, tool_call=tool_call, tool_name=name)
            _, event = self.published.pop()
            self.assertEqual((event.kind, event.member, event.activity), ("activity", "writer", activity))
        # nobody's step, and App Builder's own prompt, which the chat shows.
        step.status = step.StepStatus.SUCCEEDED
        step.save()
        for prompt in (step.prompt, self.session, None):
            llm_tool_requested.send(sender=self.setUp, prompt=prompt, tool_call=tool_call, tool_name="x")
        self.assertEqual(self.published, [])


class TestAppEventsApi(TestAppProjectBase):
    """
    Test who may open the stream of a project's events, and that a signal arrives there.

    Only the project's owner may open it. Any other user gets ``404``, including a superuser of the same account, and a
    visitor without a session gets ``401``.

    :meth:`get` opens the stream with the browser session of a user.
    :func:`~smarter.lib.django.http.event_stream.watch_for_shutdown` is replaced by a mock.
    ``test_a_signal_reaches_the_page`` sends signals for two projects through the stack's Redis, and reads one event,
    that of the project whose stream is open.
    """

    def setUp(self):
        super().setUp()
        self.project = self.new_project()
        self.url = reverse(f"{Names.namespace}:{Names.events}", kwargs={"hashed_id": self.project.hashed_id})
        patcher = patch.object(event_stream, "watch_for_shutdown")
        patcher.start()
        self.addCleanup(patcher.stop)

    def get(self, user: Any = None, url: str = "") -> Any:
        """Open the stream as a user."""
        client = Client()
        if user is not None:
            client.force_login(user)
        return client.get(url or self.url)

    def test_only_the_signed_in_owner(self):
        self.assertEqual(self.get().status_code, HTTPStatus.UNAUTHORIZED)
        # a superuser of the same account has no more right to it than anybody else.
        self.assertTrue(self.admin_user.is_superuser)
        self.assertEqual(self.get(self.admin_user).status_code, HTTPStatus.NOT_FOUND)
        self.assertEqual(
            self.get(self.non_admin_user, self.url.replace(self.project.hashed_id, "nothing")).status_code, 404
        )
        response = self.get(self.non_admin_user)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(response["Content-Type"], "text/event-stream")

    def test_a_session_that_ended(self):
        client = Client()
        client.force_login(self.non_admin_user)
        client.logout()
        self.assertEqual(client.get(self.url).status_code, HTTPStatus.UNAUTHORIZED)

    def test_only_a_get(self):
        client = Client()
        client.force_login(self.non_admin_user)
        self.assertEqual(client.post(self.url).status_code, HTTPStatus.METHOD_NOT_ALLOWED)

    def test_a_signal_reaches_the_page(self):
        """From the signal, through Redis, to the browser's stream."""
        other = self.new_project("Another app")

        events: list[str] = []

        async def read(response: Any) -> None:
            async for chunk in response.streaming_content:
                text = chunk.decode() if isinstance(chunk, bytes) else chunk
                if text == event_stream.READY:
                    for project in (other, self.project):
                        await asyncio.to_thread(
                            signals.app_file_saved.send,
                            sender=self.__class__,
                            project_id=project.pk,
                            file_id=project.pk,
                        )
                if text.startswith("data: ") and text != event_stream.READY:
                    events.append(text.removeprefix("data: "))

        response = self.get(self.non_admin_user)
        # the stream ends by itself after its first event, as it does when the server stops.
        with patch.object(event_stream, "is_shutting_down", side_effect=lambda: bool(events)):
            asyncio.run(read(response))
        self.assertEqual(len(events), 1)
        event = AppEvent.model_validate_json(events[0])
        self.assertEqual((event.kind, event.file_id), ("files", self.project.pk))
