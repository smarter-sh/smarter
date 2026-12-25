"""Test App Builder's team: starting it, its members' tools, and deleting what it leaves behind."""

from datetime import timedelta
from typing import Optional
from unittest.mock import MagicMock, patch

from django.test import Client
from django.urls import reverse
from django.utils import timezone

from smarter.apps.backoffice.llmtool.toolkit import ToolWait
from smarter.apps.backoffice.mcpserver.services.acting_user import acting_user
from smarter.apps.backoffice.orchestrator import supervisor
from smarter.apps.backoffice.orchestrator.models import (
    OrchestrationRun,
    OrchestrationStep,
    Orchestrator,
    OrchestratorHarness,
)
from smarter.apps.backoffice.orchestrator.models.orchestration_run import (
    OrchestrationRunStatus,
)
from smarter.apps.backoffice.orchestrator.models.orchestrator import (
    OrchestrationStrategy,
)
from smarter.apps.backoffice.orchestrator.plan import (
    OrchestrationPlan,
    OrchestrationPlanStep,
    PlanStepStatus,
)
from smarter.apps.backoffice.orchestrator.tests.base_classes import (
    TestOrchestratorQueuedTasksMixin,
)
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.turns import platform_turns
from smarter.apps.frontoffice.appbuilder import projects, team
from smarter.apps.frontoffice.appbuilder.api.web.contract import AppTeamRun
from smarter.apps.frontoffice.appbuilder.api.web.urls import (
    AppBuilderApiWebReverseNames,
)
from smarter.apps.frontoffice.appbuilder.assistant import (
    toolkit,
    toolkit_loader,
)
from smarter.apps.frontoffice.appbuilder.assistant import tools as tools_module
from smarter.apps.frontoffice.appbuilder.assistant.context import ProjectContext
from smarter.apps.frontoffice.appbuilder.const import (
    APP_BUILDER_TEAM_NAME,
    DESIGN_PATH,
)
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject
from smarter.apps.frontoffice.appbuilder.tasks import queue
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.prompting import (
    new_session,
)

from .base_classes import CHAT_URL, TestAppProjectBase

STATUS = OrchestrationRunStatus
WRITER_TOOLS = [tools_module.READ_FILE, tools_module.WRITE_MANIFEST, tools_module.EDIT_DESIGN]


class TestAppBuilderTeam(TestAppProjectBase, TestOrchestratorQueuedTasksMixin):
    """A project whose person has App Builder's team build the app."""

    members: list[LLMClient]
    orchestrator: Orchestrator

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.orchestrator = Orchestrator.objects.create(
            name=APP_BUILDER_TEAM_NAME, user_profile=cls.user_profile, strategy=OrchestrationStrategy.SUPERVISOR
        )
        cls.members = []
        for name, role in (("planner", "planner"), ("writer", "executor")):
            member = LLMClient.objects.create(
                name=f"app_builder_{name}", user_profile=cls.user_profile, sharing="shared", deployed=False
            )
            cls.members.append(member)
            OrchestratorHarness.objects.create(
                orchestrator=cls.orchestrator, llmclient=member, role=role, config={"tools": WRITER_TOOLS}
            )

    @classmethod
    def tearDownClass(cls):
        try:
            cls.orchestrator.delete()
            LLMClient.objects.filter(pk__in=[member.pk for member in cls.members]).delete()
        finally:
            super().tearDownClass()

    def setUp(self):
        super().setUp()
        patcher = patch.object(team, "team_orchestrator", return_value=self.orchestrator)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.project = self.new_project()
        design = {"content": "# Clinic", "written_at": timezone.now()}
        AppFile.objects.update_or_create(project=self.project, path=DESIGN_PATH, defaults=design)

    @property
    def session(self) -> Prompt:
        """The project's conversation."""
        session = self.project.prompt
        assert session is not None
        return session

    def tools(self, is_alone: bool = False) -> toolkit.AppBuilderToolkit:
        """App Builder's own tools, in a prompt of the project's."""
        context = ProjectContext.from_project(self.project, self.session.pk)
        return toolkit.AppBuilderToolkit(context, is_alone=is_alone)

    def started(self) -> OrchestrationRun:
        """Start the team as App Builder does, and return its run, which a worker has begun."""
        result = self.tools().call(tools_module.START_TEAM, {"objective": "Write every manifest."})
        self.assertEqual(result.status, "started", result.message)
        run = team.latest_run(self.session.pk)
        assert run is not None
        run.status = STATUS.RUNNING
        run.save()
        return run

    def step_of(self, run: OrchestrationRun) -> OrchestrationStep:
        """A step of the run, which the writer carries out now."""
        member = self.members[1]
        harness = OrchestratorHarness.objects.get(orchestrator=self.orchestrator, llmclient=member)
        prompt = new_session(member, CHAT_URL, "test")
        self.addCleanup(Prompt.objects.filter(pk=prompt.pk).delete)
        return OrchestrationStep.objects.create(
            run=run, harness=harness, prompt=prompt, sequence=1, status=OrchestrationStep.StepStatus.RUNNING
        )

    def load(self, prompt: Prompt, user: Optional[object] = None) -> tuple[Optional[toolkit.AppBuilderToolkit], str]:
        """Load the tools for a prompt, and return them with the instructions that the LLM got."""
        host = MagicMock(prompt=prompt, model="gpt-6-luna")
        with acting_user(user or self.non_admin_user):
            loaded = toolkit_loader.load_toolkit(host)
        if loaded is None:
            return None, ""
        _, instructions = host.replace_system_instructions.call_args.args
        return loaded, instructions

    def test_start_answer_and_cancel(self):
        """A project has one run at a time, which the person pays for, and App Builder answers and stops it."""
        run = self.started()
        self.assertEqual((run.started_by, run.prompt), (self.non_admin_user_profile, self.session))
        call = self.orchestrator_tasks["execute_orchestration_run"]
        self.assertTrue(call.delay.called or call.apply_async.called)
        again = self.tools().call(tools_module.START_TEAM, {"objective": "Again."})
        self.assertIn("still at work", again.message)
        early = self.tools().call(tools_module.ANSWER_TEAM, {"answer": "Yes."})
        self.assertEqual(early.status, "invalid")

        supervisor.ask_person(run.pk, "Which price?")
        self.assertEqual(
            self.orchestrator_tasks["report_orchestration_run"].apply_async.call_args.kwargs["args"][0], run.pk
        )
        self.assertIn("Which price?", self.tools().context.instructions())
        answer = self.tools().call(tools_module.ANSWER_TEAM, {"answer": "Ten."})
        self.assertEqual(answer.status, "started")
        self.assertEqual(self.orchestrator_tasks["continue_orchestration_run"].delay.call_args.args, (run.pk, "Ten."))

        self.orchestrator_tasks["report_orchestration_run"].apply_async.reset_mock()
        self.assertEqual(self.tools().call(tools_module.CANCEL_TEAM, {}).status, "saved")
        self.assertEqual(self.tools().call(tools_module.CANCEL_TEAM, {}).status, "invalid")
        # the person asked for that themselves.
        self.orchestrator_tasks["report_orchestration_run"].apply_async.assert_not_called()

    def test_why_it_does_not_start(self):
        AppFile.objects.filter(project=self.project, path=DESIGN_PATH).delete()
        self.assertIn("Write it first", self.tools().call(tools_module.START_TEAM, {"objective": "x"}).message)
        AppFile.objects.create(project=self.project, path=DESIGN_PATH, content="# Clinic", written_at=timezone.now())
        with patch.object(team, "team_orchestrator", return_value=None):
            self.assertIn("no team yet", self.tools().call(tools_module.START_TEAM, {"objective": "x"}).message)
        inactive = Orchestrator(name="off", is_active=False)
        with patch.object(team, "team_orchestrator", return_value=inactive):
            self.assertIn("can't start", self.tools().call(tools_module.START_TEAM, {"objective": "x"}).message)

    def test_a_member_works_in_the_project(self):
        """A member has the tools that its harness lists, in the project of the person who started the run."""
        run = self.started()
        step = self.step_of(run)
        loaded, instructions = self.load(step.prompt)
        assert loaded is not None
        names = {tool["function"]["name"] for tool in loaded.tools}
        self.assertEqual(names, set(WRITER_TOOLS))
        self.assertEqual(loaded.context.project_id, self.project.pk)
        self.assertIn("# Clinic", instructions)
        self.assertNotIn("Git and GitHub", instructions)
        self.assertNotIn("Your team", instructions)
        self.assertIn("not one of your tools", loaded.call(tools_module.APPLY, {}).message)
        # somebody else's prompt, and one that no run sent, get none.
        self.assertIsNone(self.load(step.prompt, self.admin_user)[0])
        step.status = OrchestrationStep.StepStatus.SUCCEEDED
        step.save()
        self.assertIsNone(self.load(step.prompt)[0])

    def test_another_orchestrators_member(self):
        run = self.started()
        step = self.step_of(run)
        Orchestrator.objects.filter(pk=self.orchestrator.pk).update(name="someone_elses")
        self.addCleanup(Orchestrator.objects.filter(pk=self.orchestrator.pk).update, name=APP_BUILDER_TEAM_NAME)
        self.assertIsNone(self.load(step.prompt)[0])

    def test_nobody_is_there_to_ask(self):
        """While App Builder reports by itself, it can't use what the person must allow."""
        tools = self.tools(is_alone=True)
        names = {tool["function"]["name"] for tool in tools.tools}
        self.assertFalse(names & toolkit.ATTENDED_TOOLS)
        self.assertIn(tools_module.ANSWER_TEAM, names)
        with patch.object(ProjectContext, "decide", return_value="ask"):
            self.assertEqual(tools.waits_for(tools_module.EDIT_DESIGN), ToolWait.NONE)
            refused = tools.call(tools_module.EDIT_DESIGN, {"oldText": "Clinic", "newText": "Practice"})
        self.assertEqual(refused.message, toolkit.ASK_FIRST)

    def test_saving_in_a_worker(self):
        """A member's file is saved before its step ends, because the next step may read it."""
        task = MagicMock()
        queue.save(task, 1, "a")
        task.delay.assert_called_once_with(1, "a")
        with patch.object(queue, "current_task", MagicMock()):
            queue.save(task, 2, "b")
        task.assert_called_once_with(2, "b")

    def test_forgetting_the_conversation(self):
        """The team stops, and its run and its members' conversations are deleted too."""
        run = self.started()
        step = self.step_of(run)
        projects.forget_session(self.project)
        self.assertFalse(OrchestrationRun.objects.filter(pk=run.pk).exists())
        self.assertFalse(Prompt.objects.filter(pk=step.prompt.pk).exists())
        self.assertTrue(AppProject.objects.filter(pk=self.project.pk).exists())

    def test_the_page(self):
        """The page shows the plan, without what the members told each other, and can stop the team."""
        run = self.started()
        writer = self.members[1].name
        done = OrchestrationPlanStep(
            key="1", title="Write it", llmclient=writer, message="m", status=PlanStepStatus.FAILED, answer="Private."
        )
        done.started_at = timezone.now()
        done.ended_at = done.started_at + timedelta(seconds=95)
        plan = OrchestrationPlan(steps=[done])
        supervisor.save_plan(run, plan)
        self.assertIn("- Write it (writer): failed. Private.", team.run_text(run))
        shown = AppTeamRun.from_model(run).to_json()
        expected = {"key": "1", "title": "Write it", "member": "writer", "status": "failed", "seconds": 95}
        self.assertEqual(shown["steps"], [expected])
        client = Client()
        client.force_login(self.non_admin_user)
        name = f"{AppBuilderApiWebReverseNames.namespace}:{AppBuilderApiWebReverseNames.team_cancel}"
        url = reverse(name, kwargs={"hashed_id": self.project.hashed_id})
        response = client.post(url, data="{}", content_type="application/json")
        self.assertEqual((response.status_code, response.json()["status"]), (200, "cancelled"))
        self.assertEqual(client.post(url, data="{}", content_type="application/json").status_code, 409)
        self.assertEqual(platform_turns(self.session.pk), 0)
