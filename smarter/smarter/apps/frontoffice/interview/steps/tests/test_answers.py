"""Test the person's answers to a step: :mod:`smarter.apps.frontoffice.interview.steps.answers`."""

from smarter.apps.frontoffice.interview.steps import (
    answer_for_llm,
    answer_from_text,
    answer_summary,
    check_step_answer,
)
from smarter.apps.frontoffice.interview.steps.tests.helpers import (
    MESSAGE_ID,
    StepsTestBase,
    answer,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib.typing import required


class TestAnswers(StepsTestBase):
    """Test answers read from words, the answers that fit and that don't, and the answers in words."""

    def test_answers_for_the_llm(self):
        style = self.step("style")
        self.assertEqual(
            answer_for_llm(style, [2], ""),
            'The user answered step style of the Interview, "Which one appeals to you more?".\n'
            "Option 1: A live classroom\nOption 2: A course at my own pace\nThe user prefers option 2.",
        )
        self.assertTrue(answer_for_llm(style, [], "").endswith("The user likes neither option."))
        self.assertTrue(answer_for_llm(style, [1, 2], "").endswith("The user likes both options."))
        topics = answer_for_llm(self.step("topics"), [1, 3], "French")
        self.assertIn("The user picked: Python; Prompt engineering.", topics)
        self.assertIn("an answer of their own, which is their message.", topics)
        self.assertTrue(answer_for_llm(self.step("experience"), [4], "").endswith("The user's rating: 4 out of 5."))
        self.assertEqual(answer_for_llm(self.step("projects"), [], "A game."), "")
        self.assertEqual(answer_for_llm(self.step("welcome"), [], ""), "")

    def test_answers_from_words(self):
        for name, words, picks in (
            ("topics", "2", [2]),
            ("topics", " python ", [1]),
            ("topics", "7", None),
            ("topics", "French", None),
            ("style", "both", [1, 2]),
            ("style", "Neither", []),
            ("style", "1", [1]),
            ("experience", "4", [4]),
            ("experience", "6", None),
            ("experience", "four", None),
            # the option "3" is option number 2.
            ("lists", "3", [2]),
            ("lists", "1", [1]),
        ):
            with self.subTest(name=name, words=words):
                result = answer_from_text(self.step(name), MESSAGE_ID, words)
                if picks is None:
                    self.assertIsNone(result)
                else:
                    self.assertEqual(required(result, "answer").picks, picks)

    def test_a_text_and_a_content_from_words(self):
        text = required(answer_from_text(self.step("projects"), MESSAGE_ID, "A game."), "answer")
        self.assertEqual((text.picks, text.other), ([], "A game."))
        self.assertIsNone(answer_from_text(self.step("projects"), MESSAGE_ID, "  "))
        read = required(answer_from_text(self.step("welcome"), MESSAGE_ID, "ok"), "answer")
        self.assertEqual((read.picks, read.other), ([], ""))

    def test_answers_that_fit(self):
        check_step_answer(self.row("experience"), answer([5]))
        check_step_answer(self.row("projects"), answer([], "A game."))
        check_step_answer(self.row("welcome"), answer([]))
        check_step_answer(self.row("topics"), answer([1], "French"))

    def test_answers_that_do_not_fit(self):
        for name, wrong in (
            ("experience", answer([6])),
            ("experience", answer([1, 2])),
            ("projects", answer([1], "A game.")),
            ("projects", answer([], " ")),
            ("welcome", answer([1])),
            ("welcome", answer([], "hi")),
            ("topics", answer([1, 2, 3])),
        ):
            with self.subTest(name=name, wrong=wrong):
                with self.assertRaises(SmarterValueError):
                    check_step_answer(self.row(name), wrong)

    def test_summaries(self):
        self.assertEqual(answer_summary(self.step("topics"), [1, 2], "French"), "Python, Databases, French")
        self.assertEqual(answer_summary(self.step("style"), [2], ""), "option 2")
        self.assertEqual(answer_summary(self.step("style"), [], ""), "neither")
        self.assertEqual(answer_summary(self.step("experience"), [3], ""), "3")
        self.assertEqual(answer_summary(self.step("experience"), [], ""), "")
        self.assertEqual(answer_summary(self.step("projects"), [], "A game."), "A game.")
