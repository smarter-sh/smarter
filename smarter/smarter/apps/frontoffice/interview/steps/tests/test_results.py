"""Test a quiz's feedback and review: :mod:`smarter.apps.frontoffice.interview.steps.results`."""

from smarter.apps.frontoffice.interview.steps import (
    feedback_text,
    format_points,
    review_item,
)
from smarter.apps.frontoffice.interview.steps.tests.helpers import StepsTestBase


class TestResults(StepsTestBase):
    """Test the feedback on an answer, points as people write them, and the items of a quiz's review."""

    def test_feedback(self):
        lists = self.step("lists")
        self.assertEqual(feedback_text(lists, True, 1), "That's right.")
        self.assertEqual(feedback_text(lists, False, 0), "Not quite. The right answer is: 3.")
        self.assertEqual(feedback_text(self.step("explain_loop"), False, 1.5), "That answer earned 1.5 of 2 points.")
        self.assertEqual(feedback_text(self.step("topics"), None, None), "")

    def test_points_as_people_write_them(self):
        self.assertEqual(format_points(2.0), "2")
        self.assertEqual(format_points(1.5), "1.5")

    def test_review_item_of_one_line(self):
        item = review_item("What is 1 + 2?", "2", ["The right answer: 3."])
        self.assertEqual(item, "- What is 1 + 2? Your answer: 2. The right answer: 3.")
        self.assertEqual(review_item("What is 1 + 2?", "3", []), "- What is 1 + 2? Your answer: 3.")

    def test_review_item_of_a_question_with_code(self):
        question = "What does this print?\n\n```python\nfor n in range(2):\n    print(n)\n```\n"
        item = review_item(question, "0, 1", ["The right answer: 0, 1."])
        expected = (
            "- What does this print?\n"
            "\n"
            "  ```python\n"
            "  for n in range(2):\n"
            "      print(n)\n"
            "  ```\n"
            "\n"
            "  Your answer: 0, 1. The right answer: 0, 1."
        )
        self.assertEqual(item, expected)

    def test_review_item_of_an_answer_with_code(self):
        written = "def average(numbers):\n    return sum(numbers) / len(numbers)"
        item = review_item("Write average().", written, ["Points: 2 of 2."])
        expected = (
            "- Write average().\n"
            "\n"
            "  Your answer:\n"
            "\n"
            "  ```\n"
            "  def average(numbers):\n"
            "      return sum(numbers) / len(numbers)\n"
            "  ```\n"
            "\n"
            "  Points: 2 of 2."
        )
        self.assertEqual(item, expected)
        fenced = review_item("Show a code block.", "```\nprint(1)\n```", [])
        self.assertIn("  ````\n  ```\n  print(1)\n  ```\n  ````", fenced)
        self.assertTrue(fenced.endswith("````"))
