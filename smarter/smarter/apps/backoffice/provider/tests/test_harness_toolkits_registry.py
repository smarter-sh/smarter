"""Test the harness's registry of the prompt's toolkits: offering, withdrawing, and the collision check (ADR-050)."""

from typing import cast
from unittest.mock import MagicMock, patch

from smarter.apps.backoffice.llmtool.toolkit import Toolkit
from smarter.apps.backoffice.llmtool.toolkit_loaders import ToolkitLoader
from smarter.apps.backoffice.prompt.signals import llm_tools_withdrawn
from smarter.apps.backoffice.provider.services.text_completion.lib.harness import (
    SmarterHarness,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    content_of,
    tool_result_message,
)
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib.openai.messages import content_text, system_message, user_message
from smarter.lib.unittest.base_classes import SmarterTestBase


def tool(name: str) -> dict:
    """A function tool, as a toolkit offers it."""
    return {"type": "function", "function": {"name": name, "description": "A test tool.", "parameters": {}}}


def toolkit(*names: str) -> MagicMock:
    """A stand-in for a toolkit that offers tools of these names, and is neither SignedInOnlyTools nor WithdrawsTools."""
    stand_in = MagicMock(spec=["tools", "owns"])
    stand_in.tools = [tool(name) for name in names]
    stand_in.owns.side_effect = lambda function_name: function_name in names
    return stand_in


class MemoryLikeToolkit:
    """
    A WithdrawsTools toolkit that withdraws ``remember`` once a tool's result entered the prompt.

    A real class, because isinstance() checks a runtime protocol's members on the class, where a MagicMock has none.
    """

    def __init__(self):
        self.tools = [tool("remember"), tool("forget")]
        self.withdraw_after_tool_results = MagicMock(return_value=["remember"])

    def owns(self, function_name: str) -> bool:
        """Whether the function is one of this toolkit's."""
        return function_name in ("remember", "forget")


class BuilderLikeToolkit:
    """A NeedsToolRounds toolkit, a real class for the same reason as :class:`MemoryLikeToolkit`."""

    def __init__(self, tool_rounds: int):
        self.tools = [tool("write_file")]
        self.tool_rounds = tool_rounds

    def owns(self, function_name: str) -> bool:
        """Whether the function is one of this toolkit's."""
        return function_name == "write_file"


def offered(client: SmarterHarness) -> list[str]:
    """The names of the tools in the request."""
    names = []
    for definition in client.tools or []:
        names.append(definition["function"]["name"])
    return names


class TestToolkitRegistry(SmarterTestBase):
    """Test ToolkitRegistryMixin on a harness with only the state that it reads."""

    def setUp(self):
        super().setUp()
        self.client = SmarterHarness.__new__(SmarterHarness)
        self.client._messages = [system_message("You are a test."), user_message("hi")]
        self.client.tools = None
        self.client.offered_toolkits = {}
        self.client.offered_functions = {}
        self.client._prompt = None

    def test_offer_a_toolkit(self):
        weather = toolkit("get_weather", "get_forecast")
        with patch("smarter.apps.backoffice.prompt.receivers.llm_tool_presented.send") as presented:
            self.client.offer_toolkit("weather", weather)
        self.assertEqual(offered(self.client), ["get_weather", "get_forecast"])
        self.assertIs(self.client.toolkit_named("weather"), weather)
        self.assertTrue(self.client.is_offered("get_weather"))
        self.assertFalse(self.client.is_offered("get_time"))
        self.assertEqual(presented.call_count, 2)
        self.assertIn(weather, self.client.toolkits())

    def test_two_toolkits_may_not_offer_one_function(self):
        """The collision check: a function belongs to exactly one toolkit, so the order of the toolkits never matters."""
        self.client.offer_toolkit("weather", toolkit("get_weather"))
        with self.assertRaises(SmarterConfigurationError) as raised:
            self.client.offer_toolkit("other", toolkit("get_time", "get_weather"))
        self.assertIn("get_weather", str(raised.exception))
        self.assertIsNone(self.client.toolkit_named("other"))
        self.assertEqual(offered(self.client), ["get_weather"])

    def test_a_plugin_may_not_take_a_toolkits_function(self):
        self.client.offer_toolkit("weather", toolkit("smarter_plugin_0000000016"))
        plugins = MagicMock()
        with self.assertRaises(SmarterConfigurationError):
            self.client.offer_function("smarter_plugin_0000000016", plugins)
        # the same toolkit may offer a function again, e.g. a plugin that an Interview selects a second time.
        self.client.offer_function("smarter_plugin_0000000017", plugins)
        self.client.offer_function("smarter_plugin_0000000017", plugins)

    def test_offering_a_kind_again_replaces_it(self):
        """An Interview offers the LLMClient's tools again for a step, which replaces the toolkits before."""
        self.client.offer_toolkit("weather", toolkit("get_weather"))
        replacement = toolkit("get_weather", "get_forecast")
        self.client.offer_toolkit("weather", replacement)
        self.assertEqual(offered(self.client), ["get_weather", "get_forecast"])
        self.assertIs(self.client.offered_functions["get_weather"], replacement)

    def test_withdraw_a_toolkit(self):
        self.client.offer_toolkit("weather", toolkit("get_weather"))
        self.client.offer_toolkit("time", toolkit("get_time"))
        self.client.withdraw_toolkit("weather")
        self.assertEqual(offered(self.client), ["get_time"])
        self.assertFalse(self.client.is_offered("get_weather"))
        self.assertIsNone(self.client.toolkit_named("weather"))
        # a name that the prompt has no toolkit of changes nothing.
        self.client.withdraw_toolkit("weather")
        self.assertEqual(offered(self.client), ["get_time"])

    def test_offer_toolkits_with_loaders(self):
        weather = toolkit("get_weather")
        loaders = [ToolkitLoader("weather", "unused.path"), ToolkitLoader("none", "unused.path")]
        with patch.object(ToolkitLoader, "load", side_effect=[weather, None]):
            self.client.offer_toolkits(loaders)
        self.assertIs(self.client.toolkit_named("weather"), weather)
        self.assertIsNone(self.client.toolkit_named("none"))

    def test_withdraw_tools_after_results(self):
        """A WithdrawsTools toolkit's withdrawn tools leave the request, but stay offered, so a late call is refused."""
        memory = MemoryLikeToolkit()
        # the stand-in has only the members that this test reads, so it is cast to the protocol.
        self.client.offer_toolkit("memory", cast(Toolkit, memory))
        self.client.offer_toolkit("weather", toolkit("get_weather"))
        self.assertFalse(self.client.is_withdrawn("remember"))
        with patch.object(llm_tools_withdrawn, "send") as withdrawn_sent:
            self.client.withdraw_tools_after_results()
            # a second pass withdraws nothing more, and says nothing.
            memory.withdraw_after_tool_results.return_value = []
            self.client.withdraw_tools_after_results()
        withdrawn_sent.assert_called_once_with(
            sender=self.client.withdraw_tools_after_results, prompt=None, function_names=["remember"]
        )
        self.assertEqual(offered(self.client), ["forget", "get_weather"])
        self.assertTrue(self.client.is_offered("remember"))
        self.assertTrue(self.client.is_withdrawn("remember"))
        self.assertFalse(self.client.is_withdrawn("forget"))
        self.assertFalse(self.client.is_withdrawn("get_time"))
        memory.withdraw_after_tool_results.return_value = ["remember"]
        # without a thread there is nothing to read.
        self.client._messages = None
        memory.withdraw_after_tool_results.reset_mock()
        self.client.withdraw_tools_after_results()
        memory.withdraw_after_tool_results.assert_not_called()

    def test_most_tool_rounds(self):
        """A toolkit may need more rounds than the platform's setting, and never lowers it."""
        usual = smarter_settings.max_tool_rounds
        self.client.offer_toolkit("weather", toolkit("get_weather"))
        self.assertEqual(self.client.most_tool_rounds(), usual)
        builder = BuilderLikeToolkit(usual + 10)
        self.client.offer_toolkit("builder", cast(Toolkit, builder))
        self.assertEqual(self.client.most_tool_rounds(), usual + 10)
        builder.tool_rounds = 1
        self.assertEqual(self.client.most_tool_rounds(), usual)

    def test_report_signed_in_only_tools(self):
        mcp = MagicMock(spec=["tools", "owns", "signed_in_only"])
        mcp.tools = []
        mcp.signed_in_only = ["crm_server"]
        self.client.offer_toolkit("mcp", mcp)
        self.client.offer_toolkit("weather", toolkit("get_weather"))
        self.client.plugins = []
        with (
            patch(
                "smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.toolkits.resources.current_end_user",
                return_value=None,
            ),
            patch.object(SmarterHarness, "append_note") as append_note,
        ):
            self.client.report_signed_in_only_tools()
        append_note.assert_called_once_with("Smarter left out these tools, which need a signed-in user: crm_server")

    def test_replace_system_instructions(self):
        marker = "## The tools of the "
        self.client.replace_system_instructions(marker, f"{marker}weather server: be brief.")
        self.client.replace_system_instructions(marker, f"{marker}weather server: be kind.")
        messages = self.client.messages
        assert messages is not None
        self.assertEqual(content_text(content_of(messages[0])), f"You are a test.\n\n{marker}weather server: be kind.")
        # nothing to add changes nothing.
        self.client.replace_system_instructions(marker, None)
        self.assertEqual(len(messages), 2)

    def test_replace_system_instructions_without_a_system_message(self):
        self.client._messages = [user_message("hi"), tool_result_message("x", tool_call_id="call_1", name="t")]
        self.client.replace_system_instructions("## ", "## Instructions.")
        messages = self.client.messages
        assert messages is not None
        self.assertEqual(content_text(content_of(messages[0])), "## Instructions.")
