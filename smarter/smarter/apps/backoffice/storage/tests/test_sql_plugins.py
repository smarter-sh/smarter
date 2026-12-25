"""Test SqlPlugins that read and change an app's own database, on the stack's own MariaDB."""

from pathlib import Path

from smarter.apps.backoffice.llmtool.manifest.models.sql_plugin.model import (
    SAMSqlPlugin,
)
from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.llmtool.plugin.database import SqlPlugin
from smarter.apps.backoffice.llmtool.plugin.toolkit import PluginToolkit
from smarter.apps.backoffice.llmtool.toolkit import ToolCallAnswer
from smarter.apps.backoffice.storage import server
from smarter.apps.backoffice.storage.models import Database
from smarter.lib import json

from .base_classes import TestStorageBase

DATA = Path(__file__).parent / "data"


class TestSqlPlugins(TestStorageBase):
    """An app books visits with one plugin, and lists them with another."""

    def setUp(self):
        super().setUp()
        self.database = self.ready_database()
        self.as_owner(
            self.database, "CREATE TABLE visits (id INT PRIMARY KEY AUTO_INCREMENT, patient VARCHAR(50) UNIQUE)"
        )
        self.book = self.new_plugin("book_visit.yaml")
        self.list = self.new_plugin("list_visits.yaml")

    def new_plugin(self, file_name: str) -> SqlPlugin:
        """Create one of the plugins, whose connection is the database's."""
        data = self.get_readonly_yaml_file(str(DATA / file_name))
        assert isinstance(data, dict)
        data["spec"]["connection"] = self.database.name
        name = data["metadata"]["name"]
        plugins = PluginMeta.objects.filter(user_profile=self.non_admin_user_profile, name=name)
        self.addCleanup(plugins.delete)
        return SqlPlugin(manifest=SAMSqlPlugin(**data), user_profile=self.non_admin_user_profile)

    def visits(self) -> list[str]:
        """Return the patients that the LLM sees."""
        rows = self.list.tool_call_fetch_plugin_response({})
        if not rows:
            return []
        return [row["patient"] for row in json.loads(str(rows))]

    def test_a_visit_shows_as_soon_as_it_is_booked(self):
        """Neither plugin's answers are cached."""
        self.assertEqual(self.visits(), [])
        self.assertEqual(self.book.tool_call_fetch_plugin_response({"patient": "Ada"}), {"rowsChanged": 1})
        self.assertEqual(self.visits(), ["Ada"])
        # what the LLM passes is a value, whatever it contains.
        attack = "x'); DROP TABLE v; --"
        self.assertEqual(self.book.tool_call_fetch_plugin_response({"patient": attack}), {"rowsChanged": 1})
        self.assertEqual(self.visits(), ["Ada", attack])
        for plugin in (self.book, self.list):
            answer = ToolCallAnswer(output="", plugin=plugin)
            self.assertFalse(PluginToolkit.cacheable(self.toolkit(), "smarter_plugin_0000000001", answer))

    @staticmethod
    def toolkit() -> PluginToolkit:
        """Return a toolkit, whose ``cacheable`` reads only its arguments."""
        return PluginToolkit.__new__(PluginToolkit)

    def test_the_llm_is_told_why_a_change_failed(self):
        self.book.tool_call_fetch_plugin_response({"patient": "Ada"})
        answer = self.book.tool_call_fetch_plugin_response({"patient": "Ada"})
        assert isinstance(answer, dict)
        self.assertEqual(answer["rowsChanged"], 0)
        self.assertIn("Duplicate", answer["error"])
        self.assertEqual(self.visits(), ["Ada"])

    def test_a_full_database(self):
        server.close_database(str(self.database.database_name))
        Database.objects.filter(pk=self.database.pk).update(is_full=True)
        answer = self.book.tool_call_fetch_plugin_response({"patient": "Ada"})
        assert isinstance(answer, dict)
        self.assertIn("The database is full", answer["error"])
        self.assertEqual(self.visits(), [])

    def test_a_database_that_does_not_answer(self):
        connection = self.database.connection
        assert connection is not None
        connection.port = 1
        change = connection.execute_change("DELETE FROM visits")
        self.assertIn("isn't known", str(change.error))
        self.assertIs(connection.connected, False)
