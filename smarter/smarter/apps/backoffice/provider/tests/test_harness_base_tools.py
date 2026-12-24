"""Test ToolCallDispatcher, which answers a harness's questions about a tool call with the toolkit that owns it."""

from typing import Optional
from unittest.mock import patch

from pydantic import JsonValue

from smarter.apps.backoffice.llmtool.toolkit import ToolCallAnswer, ToolWait
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base import (
    SmarterHarnessBase,
    tools,
)
from smarter.apps.core.account.models.budget import SmarterBudgetExceededError
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib import json
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase


class WeatherToolkit:
    """A toolkit whose functions start with ``weather_``, charged to a weather service."""

    def __init__(self, prefix: str = "weather_", budget_resource: Optional[str] = "weather-service"):
        self.prefix = prefix
        self.resource = budget_resource

    @property
    def tools(self) -> list[SmarterDictType]:
        return [{"type": "function", "function": {"name": f"{self.prefix}forecast"}}]

    def owns(self, function_name: str) -> bool:
        return function_name.startswith(self.prefix)

    def display_name(self, function_name: str) -> str:
        return function_name.removeprefix(self.prefix)

    def budget_resource(self, function_name: str) -> Optional[str]:
        return self.resource

    def answer(self, function_name: str, arguments: SmarterDictType) -> ToolCallAnswer:
        return ToolCallAnswer(output={"forecast": "sunny", "city": arguments.get("city")}, resource_locators=["w"])

    def cacheable(self, function_name: str, result: ToolCallAnswer) -> bool:
        return function_name.endswith("_forecast")

    def resource_name(self, function_name: str) -> Optional[str]:
        return self.resource

    def waits_for(self, function_name: str, arguments: Optional[SmarterDictType] = None) -> ToolWait:
        if function_name.endswith("_alert"):
            return ToolWait.APPROVER
        return ToolWait.NONE


class TestToolCallDispatcher(SmarterTestBase):
    """Each question about a call goes to the toolkit that owns its function, and an unowned function has defaults."""

    def setUp(self):
        super().setUp()
        self.weather = WeatherToolkit()
        self.dispatcher = tools.ToolCallDispatcher([None, self.weather, None])

    def test_the_toolkits_that_the_prompt_has(self):
        """A toolkit that the prompt doesn't have is None, and left out."""
        self.assertEqual(self.dispatcher.toolkits, [self.weather])

    def test_the_first_toolkit_that_owns_a_function_answers(self):
        """Toolkits are asked in order, so an earlier one wins a function that two would own."""
        everything = WeatherToolkit(prefix="")
        dispatcher = tools.ToolCallDispatcher([self.weather, everything])
        self.assertIs(dispatcher.toolkit_for("weather_forecast"), self.weather)
        self.assertIs(dispatcher.toolkit_for("calculator"), everything)
        self.assertIsNone(self.dispatcher.toolkit_for("calculator"))

    def test_display_name(self):
        self.assertEqual(self.dispatcher.display_name("weather_forecast"), "forecast")
        self.assertEqual(self.dispatcher.display_name("calculator"), "calculator")

    def test_resource_name(self):
        """The owning toolkit names the function's resource; an unowned function has none."""
        self.assertEqual(self.dispatcher.resource_name("weather_forecast"), "weather-service")
        self.assertIsNone(self.dispatcher.resource_name("calculator"))

    def test_waits_for(self):
        """The owning toolkit says who must agree to a call; an unowned function waits for nobody."""
        self.assertEqual(self.dispatcher.waits_for("weather_alert"), ToolWait.APPROVER)
        self.assertEqual(self.dispatcher.waits_for("weather_forecast"), ToolWait.NONE)
        self.assertEqual(self.dispatcher.waits_for("calculator"), ToolWait.NONE)

    def test_answer(self):
        result = self.dispatcher.answer("weather_forecast", {"city": "Vancouver"})
        self.assertEqual(result.output, {"forecast": "sunny", "city": "Vancouver"})
        self.assertEqual(result.resource_locators, ["w"])
        with self.assertRaises(SmarterConfigurationError):
            self.dispatcher.answer("calculator", {})

    def test_budget_refusal(self):
        """A call is refused only when its toolkit names a resource whose budget is used up."""
        with patch.object(tools, "charge_authorization") as authorize:
            self.assertIsNone(self.dispatcher.budget_refusal("weather_forecast", "TestHarness"))
            self.assertIsNone(self.dispatcher.budget_refusal("calculator", "TestHarness"))
        authorize.assert_called_once_with("weather-service", "TestHarness")
        exceeded = SmarterBudgetExceededError("This assistant has used its budget for the month.")
        with patch.object(tools, "charge_authorization", side_effect=exceeded):
            refusal_text = self.dispatcher.budget_refusal("weather_forecast", "TestHarness")
        refusal = json.loads(refusal_text)  # type: ignore[arg-type]
        self.assertEqual(refusal["error"], "budget_exceeded")
        self.assertEqual(refusal["message"], "This assistant has used its budget for the month.")

    def test_no_budget_applies(self):
        """A toolkit that names no resource, e.g. memory's, is never refused, and no budget is read."""
        dispatcher = tools.ToolCallDispatcher([WeatherToolkit(budget_resource=None)])
        with patch.object(tools, "charge_authorization") as authorize:
            self.assertIsNone(dispatcher.budget_refusal("weather_forecast", "TestHarness"))
        authorize.assert_not_called()

    def test_cacheable(self):
        """Empty and error results are never cacheable, nor an unowned function's.

        Otherwise the toolkit decides.
        """
        cases: list[tuple[str, JsonValue, bool]] = [
            ("weather_forecast", {"forecast": "sunny"}, True),
            ("weather_alerts", {"alerts": []}, False),
            ("weather_forecast", None, False),
            ("weather_forecast", "", False),
            ("weather_forecast", {"error": "no such city"}, False),
            ("calculator", "2", False),
        ]
        for function_name, output, expected in cases:
            with self.subTest(function_name=function_name, output=output):
                result = ToolCallAnswer(output=output)
                self.assertEqual(self.dispatcher.cacheable(function_name, result), expected)


class TestSmarterHarnessBaseTools(SmarterTestBase):
    """A harness without tools has no toolkits, and its dispatcher answers nothing."""

    def test_a_harness_without_tools(self):
        harness = SmarterHarnessBase.__new__(SmarterHarnessBase)
        self.assertEqual(harness.toolkits(), [])
        dispatcher = harness.tool_dispatcher()
        self.assertEqual(dispatcher.toolkits, [])
        self.assertEqual(dispatcher.display_name("calculator"), "calculator")

    def test_the_dispatcher_is_built_from_the_toolkits_at_each_use(self):
        """A prompt adds and removes toolkits as it runs, e.g. an Interview's cart."""
        harness = SmarterHarnessBase.__new__(SmarterHarnessBase)
        weather = WeatherToolkit()
        with patch.object(SmarterHarnessBase, "toolkits", return_value=[weather]):
            self.assertEqual(harness.tool_dispatcher().toolkits, [weather])
        self.assertEqual(harness.tool_dispatcher().toolkits, [])
