"""Test App Builder's tasks: what they save, in whatever order they run, and that only ``queue.py`` queues them."""

import datetime
from unittest.mock import patch

from django.utils import timezone

from smarter.apps.backoffice.prompt.models import Prompt, PromptMessage
from smarter.apps.frontoffice.appbuilder import tasks
from smarter.apps.frontoffice.appbuilder.const import DESIGN_PATH, TASK_NAME_PREFIX
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject, AppRecord
from smarter.apps.frontoffice.appbuilder.tasks import projects as project_tasks
from smarter.apps.frontoffice.appbuilder.tasks import queue
from smarter.apps.frontoffice.appbuilder.tasks import repositories as repository_tasks
from smarter.common.exceptions import SmarterValueError
from smarter.lib.openai.messages import user_message
from smarter.lib.unittest.queued_tasks import QueueConventionTests

from .base_classes import TestAppProjectBase

PREFIX = f"{TASK_NAME_PREFIX}."

MISSING_ID = 999999999

# The tests share the dev database, so the purge's cutoff is far older than any real project.
KEEP_DAYS = 10000


class TestAppBuilderTasks(QueueConventionTests, TestAppProjectBase):
    """
    Test that ``queue.py`` or Celery Beat starts every task, and that each task saves the correct data.

    Workers may run the tasks of one prompt in any order. The tests call the tasks' functions in different orders, and
    prove that the latest version of a file wins, that a withdrawn record stays withdrawn, and that an apply that
    arrives before its manifest saves the manifest too. A task for a deleted project saves nothing, and the purge
    deletes only projects without recent activity.

    :class:`~smarter.lib.unittest.queued_tasks.QueueConventionTests` provides the tests of ADR-030, rule 10. Add a new
    task to ``queued_task_names``, or to ``not_queued`` if only Celery Beat starts it.
    """

    queue_module = queue
    tasks_package = tasks
    task_name_prefix = PREFIX
    queued_task_names = {
        name: f"{PREFIX}{name}"
        for name in (
            "build_app_deboard_pack",
            "delete_app_file",
            "describe_app_project",
            "generate_app_repository",
            "save_app_apply",
            "save_app_file",
            "save_app_folder_files",
            "save_app_record",
            "save_app_secret",
            "withdraw_app_record",
        )
    }
    # Celery Beat sends it, by its name.
    not_queued = frozenset({"purge_app_projects"})

    def test_a_later_version_of_a_file_wins(self):
        """Two workers may save two versions of a file in either order."""
        project = self.new_project()
        now = timezone.now()
        later = now + datetime.timedelta(seconds=1)
        self.assertTrue(project_tasks.save_app_file(project.pk, DESIGN_PATH, "two", later.isoformat()))
        self.assertFalse(project_tasks.save_app_file(project.pk, DESIGN_PATH, "one", now.isoformat()))
        self.assertEqual(AppFile.objects.get(project=project).content, "two")
        latest = later + datetime.timedelta(seconds=1)
        self.assertTrue(project_tasks.save_app_file(project.pk, DESIGN_PATH, "three", latest.isoformat()))
        self.assertEqual(AppFile.objects.get(project=project).content, "three")

    def test_a_file_needs_a_time(self):
        with self.assertRaises(SmarterValueError):
            project_tasks.save_app_file(MISSING_ID, DESIGN_PATH, "x", "yesterday")

    def test_a_record_is_withdrawn_in_either_order(self):
        project = self.new_project()
        save = (project.pk, "key", "requirement", "Is polite.", "")
        withdraw = (project.pk, "key", "No longer.")
        for first_saved in (True, False):
            with self.subTest(first_saved=first_saved):
                AppRecord.objects.filter(project=project).delete()
                if first_saved:
                    project_tasks.save_app_record(*save)
                project_tasks.withdraw_app_record(*withdraw)
                if not first_saved:
                    project_tasks.save_app_record(*save)
                record = AppRecord.objects.get(project=project)
                self.assertEqual(record.status, AppRecord.Status.WITHDRAWN)
                self.assertEqual((record.kind, record.text), ("requirement", "Is polite."))
                self.assertEqual(record.withdrawn_reason, "No longer.")

    def test_describe(self):
        project = self.new_project()
        self.assertTrue(project_tasks.describe_app_project(project.pk, "Vet line", "Answers owners."))
        project.refresh_from_db()
        self.assertEqual((project.name, project.description), ("Vet line", "Answers owners."))
        self.app_builder_tasks["generate_app_repository"].delay.assert_called_with(project.pk)

    def test_a_manifest_is_new_applied_modified_then_deleted(self):
        """The tasks may run in either order: an apply that arrives before its manifest saves the manifest too."""
        project = self.new_project()
        start = timezone.now()
        times = [(start + datetime.timedelta(seconds=second)).isoformat() for second in range(3)]
        path = "src/backoffice/guardrails/a.yaml"
        identity = ("Guardrail", "clinic_a")

        def state():
            return AppFile.objects.get(project=project, path=path).state

        self.assertTrue(project_tasks.save_app_apply(project.pk, path, "one", times[0], *identity))
        self.assertEqual(state(), "applied")
        self.assertFalse(project_tasks.save_app_file(project.pk, path, "one", times[0], *identity))
        self.assertTrue(project_tasks.save_app_apply(project.pk, path, "one", times[0], *identity, "No such Provider."))
        file = AppFile.objects.get(project=project, path=path)
        self.assertEqual((file.state, file.apply_error), ("applied", "No such Provider."))
        project_tasks.save_app_file(project.pk, path, "two", times[1], *identity)
        file.refresh_from_db()
        self.assertEqual((file.state, file.apply_error), ("modified", ""))
        project_tasks.delete_app_file(project.pk, path, times[2])
        self.assertEqual(state(), "deleted")
        AppFile.objects.filter(project=project).update(applied_digest="")
        self.assertIsNone(state())

    def test_a_deleted_project_saves_nothing(self):
        now = timezone.now().isoformat()
        self.assertFalse(project_tasks.save_app_file(MISSING_ID, DESIGN_PATH, "x", now))
        self.assertFalse(project_tasks.save_app_record(MISSING_ID, "k", "decision", "x", ""))
        self.assertFalse(project_tasks.withdraw_app_record(MISSING_ID, "k", ""))
        self.assertFalse(project_tasks.describe_app_project(MISSING_ID, "x", ""))
        self.assertFalse(project_tasks.save_app_apply(MISSING_ID, "x", "", now, "Guardrail", "x"))
        self.assertFalse(project_tasks.save_app_secret(MISSING_ID, "x", ""))
        self.assertFalse(repository_tasks.generate_app_repository(MISSING_ID))

    def test_purge(self):
        """Only a project that nobody has worked on is deleted, with its conversation, and only if the operator says so."""
        old = timezone.now() - datetime.timedelta(days=KEEP_DAYS + 1)
        idle, talking, recent = self.new_project("idle"), self.new_project("talking"), self.new_project("recent")
        assert idle.prompt is not None
        idle_session_id = idle.prompt.pk
        for project in (idle, talking):
            assert project.prompt is not None
            PromptMessage.objects.create(prompt=project.prompt, sequence=0, role="user", message=user_message("hi"))
            AppProject.objects.filter(pk=project.pk).update(updated_at=old)
        PromptMessage.objects.filter(prompt=idle.prompt).update(created_at=old)
        with patch.object(project_tasks, "smarter_settings") as settings:
            settings.app_appbuilder_project_max_age = 0
            self.assertEqual(project_tasks.purge_app_projects(), 0)
        self.assertEqual(project_tasks.purge_app_projects(KEEP_DAYS), 1)
        self.assertFalse(AppProject.objects.filter(pk=idle.pk).exists())
        self.assertFalse(Prompt.objects.filter(pk=idle_session_id).exists())
        self.assertEqual(AppProject.objects.filter(pk__in=[talking.pk, recent.pk]).count(), 2)
