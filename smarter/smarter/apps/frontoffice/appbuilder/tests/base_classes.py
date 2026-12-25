"""Base classes of the App Builder app's tests."""

from unittest.mock import MagicMock

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.appbuilder.models import AppProject
from smarter.apps.frontoffice.appbuilder.projects import create_project, open_session
from smarter.apps.frontoffice.appbuilder.tasks import queue
from smarter.apps.frontoffice.llmclient.models import LLMClient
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
    """An LLMClient in place of App Builder's own, and projects of the account's ordinary user."""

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
