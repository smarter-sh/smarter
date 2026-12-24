"""Test the LLM's grading of a quiz's text answers: :mod:`smarter.apps.frontoffice.interview.llm.grading`."""

from smarter.apps.frontoffice.interview.engine import step_named
from smarter.apps.frontoffice.interview.llm.grading import (
    GRADER_INSTRUCTIONS,
    grading_messages,
    points_from,
)
from smarter.apps.frontoffice.interview.tests.helpers import interview_of
from smarter.lib import json
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestGrading(SmarterTestBase):
    """Test the grader's messages, and how its reply is read."""

    def setUp(self):
        super().setUp()
        self.step = step_named(interview_of("quiz.yaml"), "explain_loop")

    def test_messages(self):
        system, user = grading_messages(self.step, "It repeats code.")
        self.assertEqual(system.get(OpenAIMessageKeys.MESSAGE_CONTENT_KEY), GRADER_INSTRUCTIONS)
        question = json.loads(str(user.get(OpenAIMessageKeys.MESSAGE_CONTENT_KEY)))
        self.assertEqual(question["answer"], "It repeats code.")
        self.assertEqual(question["rubric"], self.step.rubric)
        self.assertEqual(question["points"], 2)

    def test_points(self):
        for reply, expected in (
            ('{"points": 1.5}', 1.5),
            ('```json\n{"points": 2}\n```', 2.0),
            ('{"points": 7}', 2.0),
            ('{"points": -1}', 0.0),
            ("I can't grade this.", 0.0),
            ("", 0.0),
            ('{"points": "two"}', 0.0),
        ):
            with self.subTest(reply=reply):
                self.assertEqual(points_from(reply, self.step), expected)
