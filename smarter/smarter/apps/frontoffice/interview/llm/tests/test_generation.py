"""Test the steps that the LLM fills in: :mod:`smarter.apps.frontoffice.interview.llm.generation`."""

from typing import Any

from smarter.apps.frontoffice.interview.llm.generation import (
    FILL_STEP,
    GENERATOR_INSTRUCTIONS,
    fallback_step,
    fill_tool,
    generated_step,
    generation_instructions,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.typing import required
from smarter.lib.unittest.base_classes import SmarterTestBase

INVALID = (ValueError, SAMValidationError)

GENERATE = {"instructions": "Look two courses up with stackademy_sql."}


def step(**fields: Any) -> SAMInterviewSpecStep:
    """A pair that the LLM fills in, with fields overridden."""
    data = {"name": "pick_course", "type": "pair", "prompt": "Which course?", "generate": GENERATE, **fields}
    return SAMInterviewSpecStep(**data)


class TestGeneration(SmarterTestBase):
    """Test the fill-in tool, the LLM's instructions, and the step that its arguments fill in."""

    def test_fill_tool(self):
        pair = fill_tool(step())
        function = pair["function"]
        self.assertEqual((pair["type"], function["name"]), ("function", FILL_STEP))
        options = function["parameters"]["properties"]["options"]
        self.assertEqual((options["minItems"], options["maxItems"]), (2, 2))
        self.assertIn("2000 characters", options["items"]["description"])
        choice = fill_tool(step(type="multipleChoice"))
        options = choice["function"]["parameters"]["properties"]["options"]
        self.assertEqual((options["minItems"], options["maxItems"]), (2, 10))
        self.assertIn("200 characters", options["items"]["description"])
        content = fill_tool(step(type="content"))
        self.assertEqual(content["function"]["parameters"]["required"], ["text"])

    def test_instructions(self):
        text = generation_instructions(step())
        self.assertTrue(text.startswith(GENERATOR_INSTRUCTIONS))
        self.assertIn("The step is a pair. Its question or title: Which course?", text)
        self.assertIn("exactly two options", text)
        self.assertTrue(text.endswith(f"The step's instructions: {GENERATE['instructions']}"))
        self.assertIn("2 to 10 different options", generation_instructions(step(type="multipleChoice")))
        self.assertIn("It replaces the question", generation_instructions(step(type="content")))

    def test_a_filled_pair(self):
        shown = generated_step(step(next=[{"when": "neither", "goTo": "end"}]), {"options": [" SQL 101 ", "AI 101"]})
        self.assertEqual((shown.options, shown.generate, shown.prompt), (["SQL 101", "AI 101"], None, "Which course?"))
        self.assertEqual(shown.next[0].goTo, "end")

    def test_a_filled_multiple_choice(self):
        shown = generated_step(step(type="multipleChoice", maxPicks=3), {"options": ["Go", "Rust"]})
        self.assertEqual((shown.options, shown.maxPicks), (["Go", "Rust"], 2))
        shown = generated_step(step(type="multipleChoice", maxPicks=1), {"options": ["Go", "Rust"]})
        self.assertEqual(shown.maxPicks, 1)

    def test_a_filled_content(self):
        shown = generated_step(step(type="content"), {"text": "Welcome back, Sam."})
        self.assertEqual((shown.prompt, shown.options), ("Welcome back, Sam.", None))

    def test_arguments_that_do_not_fill_the_step(self):
        arguments: object
        for arguments in (
            {"options": ["One", "Two", "Three"]},
            {"options": ["Same", "Same"]},
            {"options": ["both", "Two"]},
            {"options": ["x" * 2001, "Two"]},
            {"options": "One, Two"},
            {},
            [],
        ):
            with self.subTest(arguments=arguments), self.assertRaises(INVALID):
                generated_step(step(), arguments)
        with self.assertRaises(INVALID):
            generated_step(step(type="multipleChoice"), {"options": ["x" * 201, "Two"]})
        with self.assertRaises(INVALID):
            generated_step(step(type="content"), {"text": " "})

    def test_fallback(self):
        self.assertIsNone(fallback_step(step()))
        fallback = required(fallback_step(step(options=["SQL", "AI"])), "fallback")
        self.assertEqual((fallback.options, fallback.generate), (["SQL", "AI"], None))
        content = required(fallback_step(step(type="content")), "content")
        self.assertEqual((content.prompt, content.generate), ("Which course?", None))
