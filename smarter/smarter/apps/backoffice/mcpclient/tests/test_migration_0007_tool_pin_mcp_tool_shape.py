"""Test the mcpclient migration 0007, which stores each tool pin in the MCP SDK's Tool shape, and fingerprints it again."""

from importlib import import_module

from django.apps import apps

from smarter.apps.backoffice.mcpclient.connection import MCPToolInfo
from smarter.apps.backoffice.mcpclient.models import (
    MCPToolPin,
    MCPToolPinKind,
    MCPToolPinState,
)
from smarter.apps.backoffice.mcpclient.pins import (
    fingerprint,
    instructions_definition,
    tool_definition,
    tool_definition_json,
)
from smarter.lib.typing import SmarterDictType

from .base_classes import ECHO, MCPClientTestBase

# the module's name starts with a digit, so it can't be imported with an import statement.
migration = import_module("smarter.apps.backoffice.mcpclient.migrations.0007_tool_pin_mcp_tool_shape")


def old_definition(tool: MCPToolInfo) -> SmarterDictType:
    """A tool's definition as pins stored it before the migration."""
    definition: SmarterDictType = {
        "name": tool.name,
        "title": tool.title,
        "description": tool.description,
        "inputSchema": tool.input_schema,
        "readOnlyHint": tool.read_only,
        "destructiveHint": tool.destructive,
    }
    return definition


TOOLS = [
    MCPToolInfo(name="echo", description=ECHO, input_schema={"type": "object"}, read_only=True),
    MCPToolInfo(name="titled", description="", title="Titled", destructive=False),
    MCPToolInfo(name="plain", description="Plain.", input_schema={"type": "object", "properties": {}}),
    MCPToolInfo(name="both", description="Both.", read_only=False, destructive=True),
]


class TestConversion(MCPClientTestBase):
    """Test that the migration converts a definition, and fingerprints it, exactly as pins now does."""

    def test_converted_agrees_with_pins(self):
        for tool in TOOLS:
            with self.subTest(tool=tool.name):
                expected = tool_definition_json(tool_definition(tool))
                converted = migration.converted(old_definition(tool))
                self.assertEqual(converted, expected)
                self.assertEqual(migration.fingerprint(converted), fingerprint(expected))

    def test_a_converted_definition_is_left_alone(self):
        new = tool_definition_json(tool_definition(TOOLS[0]))
        self.assertIs(migration.converted(new), new)

    def test_forward_keeps_each_pins_state(self):
        """Every tool pin is converted and keeps its state; the instructions' pin is untouched."""
        mcpclient = self.new_mcpclient("test_mcpclient_migration_0007")
        states = [MCPToolPinState.APPROVED, MCPToolPinState.REJECTED, MCPToolPinState.PENDING, MCPToolPinState.APPROVED]
        for tool, state in zip(TOOLS, states):
            definition = old_definition(tool)
            MCPToolPin.objects.create(
                mcpclient=mcpclient,
                kind=MCPToolPinKind.TOOL,
                name=tool.name,
                fingerprint=fingerprint(definition),
                definition=definition,
                state=state,
            )
        instructions = instructions_definition("Be brief.")
        instructions_pin = MCPToolPin.objects.create(
            mcpclient=mcpclient,
            kind=MCPToolPinKind.INSTRUCTIONS,
            name="",
            fingerprint=fingerprint(instructions),
            definition=instructions,
            state=MCPToolPinState.APPROVED,
        )

        migration.forward(apps, None)
        # a second run changes nothing.
        migration.forward(apps, None)

        for tool, state in zip(TOOLS, states):
            with self.subTest(tool=tool.name):
                pin = MCPToolPin.objects.get(mcpclient=mcpclient, name=tool.name)
                expected = tool_definition_json(tool_definition(tool))
                self.assertEqual(pin.definition, expected)
                self.assertEqual(pin.fingerprint, fingerprint(expected))
                self.assertEqual(pin.state, state)
        unchanged = MCPToolPin.objects.get(pk=instructions_pin.pk)
        self.assertEqual(unchanged.fingerprint, instructions_pin.fingerprint)
        self.assertEqual(unchanged.definition, instructions)

    def test_forward_merges_definitions_that_become_the_same_tool(self):
        """Two old definitions that become the same Tool become one pin, which keeps the decision."""
        mcpclient = self.new_mcpclient("test_mcpclient_migration_0007_merge")
        tool = TOOLS[2]
        with_null_hints = old_definition(tool)
        # plain's destructiveHint is null, so a definition without it is the same Tool.
        self.assertIsNone(with_null_hints["destructiveHint"])
        without_hints = {key: value for key, value in with_null_hints.items() if key != "destructiveHint"}
        for definition, state in (
            (with_null_hints, MCPToolPinState.PENDING),
            (without_hints, MCPToolPinState.APPROVED),
        ):
            MCPToolPin.objects.create(
                mcpclient=mcpclient,
                kind=MCPToolPinKind.TOOL,
                name=tool.name,
                fingerprint=fingerprint(definition),
                definition=definition,
                state=state,
            )

        migration.forward(apps, None)

        pins = MCPToolPin.objects.filter(mcpclient=mcpclient, name=tool.name)
        self.assertEqual(pins.count(), 1)
        pin = pins.get()
        self.assertEqual(pin.state, MCPToolPinState.APPROVED)
        self.assertEqual(pin.definition, tool_definition_json(tool_definition(tool)))
