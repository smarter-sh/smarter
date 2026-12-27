"""Base classes of App Builder's tests, which provide projects, an LLMClient, and stand-ins for the Celery tasks."""

from unittest.mock import MagicMock, patch

from django.utils import timezone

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
from smarter.apps.backoffice.orchestrator.tests.base_classes import (
    TestOrchestratorQueuedTasksMixin,
)
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.appbuilder import team
from smarter.apps.frontoffice.appbuilder.assistant import toolkit
from smarter.apps.frontoffice.appbuilder.assistant import tools as tools_module
from smarter.apps.frontoffice.appbuilder.assistant.context import ProjectContext
from smarter.apps.frontoffice.appbuilder.const import (
    APP_BUILDER_TEAM_NAME,
    DESIGN_PATH,
)
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject
from smarter.apps.frontoffice.appbuilder.projects import create_project, open_session
from smarter.apps.frontoffice.appbuilder.tasks import queue
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.prompting import new_session
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueuedTasksPatcher

CHAT_URL = "http://localhost:9357/api/v1/llm-clients/test-app-builder/"
"""The url that the tests' sessions are saved with."""

GUARDRAIL = """# Stops credentials from reaching the LLM.
apiVersion: smarter.sh/v1
kind: Guardrail
metadata:
  name: {name}
  description: {description}
  version: 1.0.0
spec:
  config:
    stage: input
    category: secrets
    strategy: regex
    action: block
    pattern: secret-[0-9]+
"""
"""A valid manifest, whose name and description are filled in with str.format()."""


class TestAppBuilderQueuedTasksMixin(SmarterTestBase):
    """
    Keep every App Builder task from reaching a worker, for a whole test class (ADR-030, rule 10).

    :attr:`app_builder_tasks` holds a stand-in for each task that
    :mod:`smarter.apps.frontoffice.appbuilder.tasks.queue` holds, by its function's name. List it last among a test
    class's bases, so that it comes just before :class:`SmarterTestBase`.
    """

    app_builder_tasks: dict[str, MagicMock]
    _app_builder_tasks_patcher: QueuedTasksPatcher

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._app_builder_tasks_patcher = QueuedTasksPatcher(queue)
        cls.app_builder_tasks = cls._app_builder_tasks_patcher.start()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._app_builder_tasks_patcher.stop()

    def setUp(self):
        """Forget the calls that an earlier test queued."""
        super().setUp()
        self._app_builder_tasks_patcher.forget()


class TestAppProjectBase(TestAccountMixin, TestAppBuilderQueuedTasksMixin):
    """
    Provide projects of the account's ordinary user, and an LLMClient in place of App Builder's own.

    A project is private to its owner, and the tests must show that not even an administrator can open it.
    :meth:`new_project` therefore creates each project for the ordinary user, and the account's superuser serves as
    somebody else.

    :attr:`llmclient` belongs to the superuser, and stands in for the LLMClient that ``manage.py
    initialize_app_builder`` creates, which a test database may not have. :meth:`new_project` opens the project's chat
    session with it, and deletes the project and the session after the test. Celery tasks are recorded, and not sent to
    a worker.
    """

    llmclient: LLMClient

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.llmclient = LLMClient.objects.create(
            name=f"test_app_builder_{cls.hash_suffix}", user_profile=cls.user_profile
        )

    @classmethod
    def tearDownClass(cls):
        try:
            AppProject.objects.filter(user_profile__account=cls.account).delete()
            Prompt.objects.filter(llmclient=cls.llmclient).delete()
            cls.llmclient.delete()
        finally:
            super().tearDownClass()

    def new_project(self, name: str = "Clinic assistant") -> AppProject:
        """Create a project of the ordinary user's, with its chat session, and delete both after the test."""
        project = create_project(self.non_admin_user_profile, name)
        self.addCleanup(AppProject.objects.filter(pk=project.pk).delete)
        session = open_session(project, self.llmclient, CHAT_URL)
        self.addCleanup(Prompt.objects.filter(pk=session.pk).delete)
        return project


STATUS = OrchestrationRunStatus
WRITER_TOOLS = [tools_module.READ_FILE, tools_module.WRITE_MANIFEST, tools_module.EDIT_DESIGN]


class TestAppBuilderTeamBase(TestAppProjectBase, TestOrchestratorQueuedTasksMixin):
    """
    Provide a project whose app is built by App Builder's team.

    ``setUpClass`` creates an Orchestrator with the team's name, and two members: a planner, and a writer that has the
    :data:`WRITER_TOOLS`. ``setUp`` makes :func:`~smarter.apps.frontoffice.appbuilder.team.team_orchestrator` return
    this Orchestrator, and creates a project with a design document, without which the team does not start.

    No worker executes a run and no LLM is called, because the tasks of App Builder and of the Orchestrator are recorded
    instead of sent. The methods do what a worker would do:

    - :meth:`tools` returns App Builder's tools for the project.
    - :meth:`started` starts the team with the ``smarter_app_start_team`` tool, and marks its run as running.
    - :meth:`step_of` adds a running step to a run, which the writer carries out in a conversation of its own.
    """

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
