"""Tests for smarter.apps.backoffice.mcpserver.protocol.tools.public, the base class of every tool, and smarter.apps.backoffice.mcpserver.protocol.toolsets."""

from smarter.apps.backoffice.mcpserver.exceptions import SmarterMCPServerToolError
from smarter.apps.backoffice.mcpserver.protocol.tools.public import simplify_schema
from smarter.apps.backoffice.mcpserver.protocol.tools.reading import ReadFileTool
from smarter.apps.backoffice.mcpserver.protocol.tools.search import (
    SearchDocumentationTool,
)
from smarter.apps.backoffice.mcpserver.protocol.toolsets import PUBLIC_TOOL_CLASSES
from smarter.lib.typing import required

from .base_classes import MCPServerTestBase


class TestPublicTool(MCPServerTestBase):
    """Test what every tool of the public endpoint of one repository, and of all of them, has in common."""

    # -------------------------------------------------------------------------
    # schemas and scopes
    # -------------------------------------------------------------------------
    def test_input_schema_of_one_repository(self):
        """The public endpoint of one repository offers no repository argument."""
        for tool_class in PUBLIC_TOOL_CLASSES:
            with self.subTest(tool=tool_class.name):
                schema = tool_class(self.single()).input_schema()
                self.assertEqual(schema["type"], "object")
                self.assertFalse(schema["additionalProperties"])
                self.assertNotIn("repository", schema["properties"])
                self.assertNotIn("title", schema)
                self.assertNotIn("description", schema)
                for prop in schema["properties"].values():
                    self.assertNotIn("anyOf", prop)
                    self.assertNotIn("title", prop)

    def test_input_schema_of_all_repositories(self):
        """The public endpoint of every repository names them, and requires one where a tool needs it."""
        names = [repository.name for repository in self.repositories]
        for tool_class in PUBLIC_TOOL_CLASSES:
            with self.subTest(tool=tool_class.name):
                schema = tool_class(self.all()).input_schema()
                if not tool_class.uses_repository:
                    self.assertNotIn("repository", schema["properties"])
                    continue
                self.assertEqual(schema["properties"]["repository"]["enum"], names)
                self.assertEqual("repository" in schema.get("required", []), tool_class.requires_repository)
        self.assertEqual(ReadFileTool(self.all()).input_schema()["required"], ["repository", "path"])

    def test_definition(self):
        """Only the GitHub tools reach beyond the platform, and only the operations write."""
        writes = {"create_issue", "comment_on_issue", "close_issue", "create_pull_request"}
        open_world = writes | {"search_issues", "read_issue"}
        for tool_class in PUBLIC_TOOL_CLASSES:
            with self.subTest(tool=tool_class.name):
                definition = tool_class(self.single()).definition()
                self.assertEqual(definition.name, tool_class.name)
                annotations = required(definition.annotations, "definition.annotations")
                self.assertEqual(annotations.read_only_hint, tool_class.name not in writes)
                self.assertEqual(annotations.idempotent_hint, tool_class.name not in writes)
                self.assertEqual(annotations.open_world_hint, tool_class.name in open_world)
                self.assertFalse(annotations.destructive_hint)

    def test_simplify_schema(self):
        """Optional fields lose their null variant and null default."""
        schema = simplify_schema(
            {
                "title": "X",
                "description": "doc",
                "properties": {"a": {"title": "A", "anyOf": [{"type": "string"}, {"type": "null"}], "default": None}},
            }
        )
        self.assertEqual(schema, {"properties": {"a": {"type": "string"}}})

    def test_scope_resolve(self):
        """A tool call names one of the scope's repositories, or none."""
        scope = self.all()
        self.assertEqual(scope.resolve(self.code_repository.name, required=True), self.code_repository)
        self.assertIsNone(scope.resolve(None, required=False))
        with self.assertRaises(SmarterMCPServerToolError):
            scope.resolve(None, required=True)
        with self.assertRaises(SmarterMCPServerToolError):
            scope.resolve("smarter-not-a-repository", required=False)
        self.assertEqual(self.single().resolve(self.code_repository.name, required=True), self.docs_repository)

    def test_invalid_arguments(self):
        """Arguments are validated, and the problems are explained."""
        tool = SearchDocumentationTool(self.single())
        with self.assertRaisesRegex(SmarterMCPServerToolError, "query"):
            tool.call({})
        with self.assertRaisesRegex(SmarterMCPServerToolError, "limit"):
            tool.call({"query": "x", "limit": 1000})
        with self.assertRaisesRegex(SmarterMCPServerToolError, "unexpected"):
            tool.call({"query": "x", "unexpected": True})

    def test_single_scope_ignores_repository(self):
        """The public endpoint of one repository ignores a repository argument."""
        text = SearchDocumentationTool(self.single()).call({"query": "custom domain", "repository": "anything"})
        self.assertIn("custom-domains.rst", text)
