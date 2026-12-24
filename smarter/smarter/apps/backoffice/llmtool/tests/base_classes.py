"""Unit test class."""

# pylint: disable=W0104

import copy
import os
import secrets
from datetime import timedelta
from typing import TYPE_CHECKING, Optional
from unittest.mock import MagicMock

from django.utils import timezone

from smarter.apps.backoffice.connection.manifest.models.common.connection.model import (
    SAMConnectionCommon,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.model import (
    SAMPluginCommon,
)
from smarter.apps.backoffice.llmtool.manifest.models.static_plugin.model import (
    SAMStaticPlugin,
)
from smarter.apps.backoffice.llmtool.models import PluginMeta, ToolCallApproval
from smarter.apps.backoffice.llmtool.plugin.static import StaticPlugin
from smarter.apps.backoffice.llmtool.tasks import queue
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.journal.tests.base_classes import TestJournalQueuedTasksMixin
from smarter.apps.core.manifest.models import AbstractSAMBase
from smarter.common.exceptions import SmarterValueError
from smarter.common.utils import get_readonly_yaml_file
from smarter.lib import json, logging
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueuedTasksPatcher, queued_calls

if TYPE_CHECKING:
    from smarter.apps.backoffice.prompt.models import Prompt
    from smarter.apps.frontoffice.llmclient.models import LLMClient

HERE = os.path.abspath(os.path.dirname(__file__))
DATA_PATH = os.path.join(HERE, "data")
STATIC_PLUGIN_NAME = "test_plugin_app_static_plugin"
"""The name of the StaticPlugin in ./data/static-plugin.yaml."""

logger = logging.getSmarterLogger(__name__)


class TestLLMToolQueuedTasksMixin(SmarterTestBase):
    """
    Keep every llmtool task from reaching a worker, for a whole test class (ADR-030, rule 10).

    It patches ``delay`` and ``apply_async`` on every task that :mod:`smarter.apps.backoffice.llmtool.tasks.queue` holds, e.g.
    ``create_plugin_selector_history``, which selecting a plugin queues, from ``setUpClass`` to ``tearDownClass``,
    with :class:`~smarter.lib.unittest.queued_tasks.QueuedTasksPatcher`. :attr:`llmtool_tasks` holds a stand-in for
    each task, by its function's name, which :meth:`setUp` resets:

    .. code-block:: python

        self.llmtool_tasks["create_plugin_selector_history"].delay.assert_called_once()

    Don't use it in a test that sends real tool calls to the tool worker, since it patches ``run_tool_call`` too.
    List it last among a test class's bases, so that it comes just before :class:`SmarterTestBase`.
    """

    llmtool_tasks: dict[str, MagicMock]
    _llmtool_tasks_patcher: QueuedTasksPatcher

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._llmtool_tasks_patcher = QueuedTasksPatcher(queue)
        cls.llmtool_tasks = cls._llmtool_tasks_patcher.start()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._llmtool_tasks_patcher.stop()

    def setUp(self):
        """Forget the calls that the class's fixtures, or an earlier test, queued."""
        super().setUp()
        self.forget_llmtool_tasks()

    def forget_llmtool_tasks(self) -> None:
        """Forget every call recorded so far, e.g. those that a test's own fixture queued, before what it tests."""
        self._llmtool_tasks_patcher.forget()

    def llmtool_calls(self, name: str) -> list[SmarterDictType]:
        """
        Return the keyword arguments of each time a task was queued, whether with ``delay`` or ``apply_async``.

        :param name: The task's function's name, e.g. ``create_plugin_selector_history``.
        :returns: The arguments of each call, in order.
        """
        calls = queued_calls(self.llmtool_tasks[name])
        return calls


class ManifestTestsMixin(SmarterTestBase):
    """Mixin class for high level SAM pydantic model tests."""

    @property
    def model(self) -> AbstractSAMBase:
        raise NotImplementedError("Subclasses must implement this method")


class TestPluginClassBase(TestAccountMixin):
    """Base class for testing all plugin and connection models."""

    _manifest_path: Optional[str] = None
    _manifest: Optional[SmarterDictType] = None
    _manifest_data: Optional[SmarterDictType] = None
    _model: Optional[AbstractSAMBase] = (
        None  # any of SAMApiConnection, SAMSqlConnection, SAMStaticPlugin, SAMApiPlugin, SAMPluginSql
    )

    def setUp(self):
        """We use different manifest test data depending on the test case."""
        super().setUp()
        self._manifest = None
        self._manifest_path = None
        self._manifest_data = None
        self._model = None

    @property
    def manifest_path(self) -> Optional[str]:
        return self._manifest_path

    @manifest_path.setter
    def manifest_path(self, value: str):
        self._manifest_path = value
        self._manifest = None
        self._manifest_data = None
        self._model = None

    @property
    def manifest(self) -> Optional[SmarterDictType]:
        if not self._manifest and self.manifest_path:
            logger.info("Loading manifest from %s", self.manifest_path)
            self._manifest = get_readonly_yaml_file(self.manifest_path)
            self.assertIsNotNone(self._manifest)
        return self._manifest

    @property
    def manifest_data(self) -> Optional[SmarterDictType]:
        # a copy of the manifest, as a dict
        if not self._manifest_data:
            if not self.manifest:
                raise SmarterValueError(f"{self.__class__.__name__}.manifest_data() called but manifest is None")
            logger.info("copying the manifest")
            self._manifest_data = parse_manifest(json.dumps(self.manifest))
            self.assertIsNotNone(self._manifest_data)
        return self._manifest_data

    @property
    def model(self) -> AbstractSAMBase:
        raise NotImplementedError("Subclasses must implement this method")

    def load_manifest(self, filename: str) -> None:
        self.manifest_path = os.path.join(HERE, "mock_data", filename)
        self.assertIsNotNone(self.manifest)


class TestPluginBase(TestPluginClassBase):
    """Base class for testing connection models."""

    plugin_meta: Optional[PluginMeta] = None
    _connection_manifest_path: Optional[str] = None
    _connection_manifest: Optional[str] = None
    _connection_manifest_data: Optional[SmarterDictType] = None
    _connection_model: Optional[SAMConnectionCommon] = None  # any of SAMApiConnection, SAMSqlConnection

    @property
    def model(self) -> SAMPluginCommon:
        raise NotImplementedError("Subclasses must implement this method")

    # connection_manifest_path, connection_manifest, connection_manifest_data and connection_model
    # come from the connection test mixin that each subclass also inherits, e.g. SqlConnectionTestMixin.


def get_data_path(filename: str) -> str:
    """
    Return the full path of a file in ./data.

    :param filename: The name of a file in ./data.
    :type filename: str
    :returns: The file's full path.
    :rtype: str
    """
    return os.path.join(DATA_PATH, filename)


def get_test_data(filename: str) -> SmarterDictType:
    """
    Return the parsed contents of a yaml file in ./data.

    :param filename: The name of a yaml file in ./data.
    :type filename: str
    :returns: The file's parsed contents.
    :rtype: SmarterDictType
    """
    return get_readonly_yaml_file(get_data_path(filename))


class PluginAppTestBase(TestAccountMixin):
    """
    Base class for the plugin app's high level tests.

    In addition to the TestAccountMixin account, admin user and non-admin
    user, it creates ``static_plugin``, a StaticPlugin owned by the admin
    user's profile, from ./data/static-plugin.yaml. Every plugin owned by
    the account is deleted in tearDownClass().

    Tests that create, modify or delete plugins use :meth:`new_static_plugin`
    to create throwaway plugins, which are deleted when the test ends.
    """

    static_plugin_yaml: SmarterDictType
    static_plugin: StaticPlugin

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.static_plugin_yaml = get_test_data("static-plugin.yaml")
        cls.static_plugin = StaticPlugin(
            manifest=cls.static_manifest(STATIC_PLUGIN_NAME), user_profile=cls.user_profile
        )

    @classmethod
    def tearDownClass(cls):
        try:
            PluginMeta.objects.filter(user_profile__account=cls.account).delete()
        # pylint: disable=W0718
        except Exception as e:
            logger.warning("cleanup failed: %s", e)
        finally:
            super().tearDownClass()

    @classmethod
    def static_manifest(cls, name: str) -> SAMStaticPlugin:
        """
        Return a StaticPlugin Pydantic manifest based on ./data/static-plugin.yaml.

        :param name: The plugin's name.
        :type name: str
        :returns: The manifest.
        :rtype: SAMStaticPlugin
        """
        data = copy.deepcopy(cls.static_plugin_yaml)
        data["metadata"]["name"] = name
        data["spec"]["sharing"] = "shared"
        return SAMStaticPlugin(**data)

    def new_static_plugin(self, name: str, user_profile=None) -> StaticPlugin:
        """
        Create a throwaway StaticPlugin, which is deleted when the test ends.

        :param name: The plugin's name.
        :type name: str
        :param user_profile: The plugin's owner. Defaults to the admin user's profile.
        :type user_profile: Optional[UserProfile]
        :returns: The new plugin.
        :rtype: StaticPlugin
        """
        user_profile = user_profile or self.user_profile
        plugin = StaticPlugin(manifest=self.static_manifest(name), user_profile=user_profile)
        self.assertTrue(plugin.ready)
        self.addCleanup(self.delete_plugin_by_name, name, user_profile)
        return plugin

    @staticmethod
    def delete_plugin_by_name(name: str, user_profile=None) -> None:
        """
        Delete a plugin, if it exists.

        :param name: The plugin's name.
        :type name: str
        :param user_profile: The plugin's owner. Defaults to any owner.
        :type user_profile: Optional[UserProfile]
        """
        qs = PluginMeta.objects.filter(name=name)
        if user_profile is not None:
            qs = qs.filter(user_profile=user_profile)
        qs.delete()


class ApprovalsTestBase(TestAccountMixin, TestJournalQueuedTasksMixin, TestLLMToolQueuedTasksMixin):
    """
    Base class of the tests of the approvals package: an LLMClient of the test account, and a chat session of it.

    The account's admin user is the LLMClient's approver, by default. Every request for approval of the session is
    deleted after each test, and nothing that a test queues reaches a worker: neither the app's tasks nor the journal's.
    """

    llmclient: "LLMClient"
    prompt: "Prompt"

    @classmethod
    def setUpClass(cls):
        # imported here: the llmclient and prompt apps import this app.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.prompt.models import Prompt
        from smarter.apps.frontoffice.llmclient.models import LLMClient

        super().setUpClass()
        cls.llmclient = LLMClient.objects.create(
            name=f"test_approvals_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            description="Test LLMClient for tool call approvals",
            version="1.0.0",
            deployed=False,
            app_name="Smarter",
        )
        cls.prompt = Prompt.objects.create(
            session_key=secrets.token_hex(32),
            user_profile=cls.user_profile,
            llmclient=cls.llmclient,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.test.com",
        )

    @classmethod
    def tearDownClass(cls):
        try:
            ToolCallApproval.objects.filter(prompt=cls.prompt).delete()
            cls.prompt.delete()
            cls.llmclient.delete()
        finally:
            super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.addCleanup(ToolCallApproval.objects.filter(prompt=self.prompt).delete)

    def set_approval(self, approval: Optional[SmarterDictType]) -> None:
        """
        Set the LLMClient's ``spec.config.approval``, for this test only.

        :param approval: The settings, or None for the defaults.
        """
        type(self.llmclient).objects.filter(pk=self.llmclient.pk).update(approval=approval)
        self.llmclient.refresh_from_db()
        self.addCleanup(self.reset_approval)

    def reset_approval(self) -> None:
        """Give the LLMClient the default approval settings again, in the database and in memory."""
        type(self.llmclient).objects.filter(pk=self.llmclient.pk).update(approval=None)
        self.llmclient.refresh_from_db()

    def pending_approval(self, tool_call_id: str = "call_1", **fields) -> ToolCallApproval:
        """
        Create a request for approval that waits, decided by the admin user.

        :param tool_call_id: The tool call's id.
        :param fields: Fields to set instead of the defaults.
        :returns: The request.
        """
        values: SmarterDictType = {
            "prompt": self.prompt,
            "account": self.account,
            "tool_call_id": tool_call_id,
            "function_name": "send_email",
            "tool_name": "send_email",
            "resource_name": "mail",
            "arguments": {"to": "someone"},
            "requested_by": self.non_admin_user,
            "expires_at": timezone.now() + timedelta(hours=1),
        }
        values.update(fields)
        approval = ToolCallApproval.objects.create(**values)
        approval.approvers.set([self.admin_user])
        return approval
