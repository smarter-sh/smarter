"""Test :mod:`smarter.apps.backoffice.visitor.profiles.tools`."""

from smarter.apps.backoffice.prompt.models import PromptToolCall
from smarter.apps.backoffice.visitor.profiles.tools import (
    MCPCLIENT_LOCATOR_PREFIX,
    is_ranked,
    rankable_value,
    tool_choices,
    tool_trait,
)
from smarter.lib import json
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestTools(SmarterTestBase):
    """Test which tool parameters count as tastes, without the database."""

    def test_rankable_value(self):
        for value, expected in (
            (True, "true"),
            (False, "false"),
            (3, "3"),
            (0.5, "0.5"),
            (101, None),
            (-1, None),
            ("Watercolor", "watercolor"),
            ("oil painting", "oil painting"),
            ("a cat sitting on a red mat", None),
            ("x" * 41, None),
            ("2024-01-01", None),
            ("someone@example.com", None),
            ("https://example.com", None),
            (["a"], None),
            ({"a": 1}, None),
            (None, None),
        ):
            with self.subTest(value=value):
                self.assertEqual(rankable_value(value), expected)

    def test_tool_trait(self):
        self.assertEqual(tool_trait("generate_image", "style"), "tool:generate_image:style")

    def test_is_ranked(self):
        plugin_call = PromptToolCall(function_name="search_images", resource_locator="imagesearchplugin-rabc")
        mcp_call = PromptToolCall(function_name="place_order", resource_locator=f"{MCPCLIENT_LOCATOR_PREFIX}rabc")
        self.assertTrue(is_ranked(plugin_call, []))
        self.assertFalse(is_ranked(mcp_call, []))
        self.assertTrue(is_ranked(mcp_call, ["place_order"]))

    def test_tool_choices(self):
        call = PromptToolCall(
            function_name="draw", function_args=json.dumps({"style": "ink", "prompt": "a long free text"})
        )
        self.assertEqual(tool_choices(call), [("tool:draw:style", "ink")])
        self.assertEqual(tool_choices(PromptToolCall(function_name="draw", function_args="not json")), [])
        self.assertEqual(tool_choices(PromptToolCall(function_name="draw", function_args="[1]")), [])
        self.assertEqual(tool_choices(PromptToolCall(function_name="draw", function_args=None)), [])
