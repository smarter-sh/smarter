"""Test App Builder's signals, and the log entries that their receivers write."""

import logging
import re
from pathlib import Path
from unittest.mock import Mock, patch

from django.dispatch import Signal
from django.utils import timezone

from smarter.apps.frontoffice.appbuilder import projects, receivers, signals
from smarter.apps.frontoffice.appbuilder.const import ARCHITECTURE_PATH
from smarter.apps.frontoffice.appbuilder.folder import git
from smarter.apps.frontoffice.appbuilder.models import AppFile
from smarter.apps.frontoffice.appbuilder.tasks import projects as tasks
from smarter.apps.frontoffice.appbuilder.tasks import repositories
from smarter.lib.unittest.log_capture import WrappedLoggerCapture
from smarter.lib.unittest.receivers import ReceiversTestMixin

from .base_classes import TestAppBuilderQueuedTasksMixin, TestAppProjectBase

APP = Path(signals.__file__).parent
PATH = "src/backoffice/guardrails/dosage.yaml"


class TestAppBuilderReceiversArguments(ReceiversTestMixin, TestAppBuilderQueuedTasksMixin):
    """
    Call each of App Builder's receivers with mock arguments, to prove that it runs without an error.

    :class:`~smarter.lib.unittest.receivers.ReceiversTestMixin` finds the receivers in the module, so a new receiver is
    tested automatically. It omits ``app_manifests_changed_receiver``, which draws a real project's diagram.
    :class:`TestAppBuilderSignals` tests that one.
    """

    receivers_module = receivers
    skip = ("app_manifests_changed_receiver",)


class TestAppBuilderSignals(TestAppProjectBase):
    """
    Test that App Builder sends a signal for each event, and that the receivers log it without private data.

    An operator reads the log to reconstruct what happened to an app. The tests create, rename and delete real projects,
    and check the order and the wording of the log entries. Two tests examine the declared signals: each is sent
    somewhere and has a receiver, and each operation that can start can also succeed or fail.

    :meth:`setUp` captures the receivers' log. :meth:`story` returns the entries about one app, and fails the test if
    the log contains the word ``private``, which the tests use in names, texts and errors. Generating a repository and
    running git are mocked.
    """

    def setUp(self):
        super().setUp()
        self.capture = WrappedLoggerCapture(self, receivers.logger)

    def story(self, project_id: int) -> str:
        """What the log says about an app."""
        self.assertNotIn("private", self.capture.text())
        lines = [line for line in self.capture.text().splitlines() if f"app {project_id}:" in line]
        return "\n".join(lines)

    def test_every_signal_is_sent_and_received(self):
        """No signal is declared without something that sends it, or without a receiver that tells it."""
        source = ""
        for path in APP.rglob("*.py"):
            if "tests" not in path.parts and path.name not in ("signals.py", "receivers.py"):
                source += path.read_text(encoding="utf-8")
        for name in signals.__all__:
            with self.subTest(signal=name):
                signal = getattr(signals, name)
                self.assertIsInstance(signal, Signal)
                self.assertTrue(signal.has_listeners())
                # it is sent by its name, or chosen first: signal = app_git_succeeded if ... else app_git_failed
                self.assertRegex(source, rf"\b{name}\.send\(|signal = .*\b{name}\b")

    def test_every_operation_ends(self):
        """What is announced as initiated is announced as succeeded or failed, too."""
        for name in signals.__all__:
            operation = re.sub("_initiated$", "", name)
            if operation != name:
                self.assertIn(f"{operation}_succeeded", signals.__all__)
                self.assertIn(f"{operation}_failed", signals.__all__)

    def test_a_name_generates_the_repository(self):
        """An app that is created, renamed or described has its repository generated."""
        generate = self.app_builder_tasks["generate_app_repository"].delay
        generate.reset_mock()
        project = projects.create_project(self.non_admin_user_profile, "Vet")
        self.addCleanup(projects.delete_project, project)
        generate.assert_called_once_with(project.pk)
        generate.reset_mock()
        projects.rename_project(project, "Vet line")
        generate.assert_called_once_with(project.pk)
        generate.reset_mock()
        tasks.describe_app_project(project.pk, "Vet desk", "Answers owners.")
        generate.assert_called_once_with(project.pk)

    def test_changed_manifests_are_drawn(self):
        project = self.new_project()
        signals.app_manifests_changed.send(sender=self.__class__, project_id=project.pk, project=project)
        self.assertTrue(AppFile.objects.filter(project=project, path=ARCHITECTURE_PATH).exists())
        self.assertIn("drew its architecture", self.story(project.pk))

    def test_the_repository_is_generated(self):
        """Running smarter-cookiecutter is announced when it starts, and when it succeeds."""
        project = self.new_project()
        with patch.object(repositories, "generate_files", return_value={"README.md": "private text"}):
            self.assertTrue(repositories.generate_app_repository(project.pk))
        story = self.story(project.pk)
        self.assertIn("generating its repository from smarter-cookiecutter", story)
        self.assertIn("generated its repository, 1 files", story)

    def test_the_repository_cannot_be_generated(self):
        """A failure is announced by the exception's class, without its message."""
        project = self.new_project()
        with patch.object(repositories, "generate_files", side_effect=OSError("a private path")):
            with self.assertRaises(OSError):
                repositories.generate_app_repository(project.pk)
        story = self.story(project.pk)
        self.assertIn("its repository couldn't be generated (OSError), will retry: False", story)
        self.assertNotIn("generated its repository", story)

    def test_a_failed_generation_is_retried(self):
        """The announcement says whether Celery tries again, which it does until the last attempt."""
        project = self.new_project()
        last = repositories.MAXIMUM_RETRIES
        for retries, will_retry in ((0, True), (last, False)):
            with self.subTest(retries=retries):
                request = Mock(called_directly=False, retries=retries)
                with (
                    patch.object(repositories, "generate_files", side_effect=OSError("a private path")),
                    patch.object(repositories, "current_task", Mock(request=request)),
                    self.assertRaises(OSError),
                ):
                    repositories.generate_app_repository(project.pk)
                self.assertIn(f"will retry: {will_retry}", self.story(project.pk))

    def test_an_apps_story(self):
        """An app's conversation, its file and its end are told in order, without what the person wrote."""
        project = projects.create_project(self.non_admin_user_profile, "private name")
        project_id = project.pk
        session = projects.open_session(project, self.llmclient, "http://localhost:9357/")
        session_id = session.pk
        now = timezone.now().isoformat()
        tasks.save_app_file(project_id, PATH, "private text", now)
        tasks.delete_app_file(project_id, PATH, timezone.now().isoformat())
        projects.forget_session(project)
        projects.delete_project(project)
        story = self.story(project_id)
        expected = [
            "created",
            f"its conversation started, session {session_id}",
            "saved file",
            "deleted file",
            f"session {session_id}, was deleted",
            f"app {project_id}: deleted",
        ]
        position = -1
        for text in expected:
            found = story.find(text, position + 1)
            self.assertGreater(found, position, f"{text!r} is missing, or out of order, in:\n{story}")
            position = found

    def test_git(self):
        """A git command is announced when it starts, and how it ended."""
        folder = type("Folder", (), {"project_id": 42})()
        for succeeded, ending in ((True, "succeeded"), (False, "failed")):
            with self.subTest(succeeded=succeeded):
                outcome = git.GitOutcome(succeeded=succeeded, message="private output")
                with patch.object(git, "run_commands", return_value=outcome):
                    git.run_git(folder, "push", "private message")  # type: ignore[arg-type]
                self.assertIn("git push started", self.story(42))
                self.assertIn(f"git push {ending}", self.story(42))

    def test_failures_are_warnings(self):
        signals.app_apply_failed.send(sender=self.__class__, project_id=42, count=2)
        self.assertIn("app 42: 2 manifests weren't applied", self.capture.text(logging.WARNING))
