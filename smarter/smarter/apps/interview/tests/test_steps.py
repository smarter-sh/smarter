"""Test how the chat shows an Interview's steps and reads their answers: :mod:`smarter.apps.interview.steps`."""

from smarter.apps.catalog.cart import Cart, add_line
from smarter.apps.catalog.cart.tests.helpers import cola, margherita
from smarter.apps.catalog.tests.helpers import manifest_spec
from smarter.apps.interview.engine import step_named
from smarter.apps.interview.models import InterviewSession
from smarter.apps.interview.steps import (
    CART_HINT_TEXT,
    CHECK_OUT_TITLE,
    answer_for_llm,
    answer_from_text,
    answer_summary,
    cart_progress,
    check_step_answer,
    content_choice_for,
    feedback_text,
    format_points,
    review_item,
    step_as_shown,
    step_text,
)
from smarter.apps.interview.tests.helpers import interview_of
from smarter.apps.prompt.contract.models import PromptChatApiContentChoiceAnswer
from smarter.apps.prompt.models import ContentChoice
from smarter.common.exceptions import SmarterValueError
from smarter.lib.typing import required
from smarter.lib.unittest.base_classes import SmarterTestBase

MESSAGE_ID = "m1"


def answer(picks: list[int], other: str = "") -> PromptChatApiContentChoiceAnswer:
    """An answer to the message MESSAGE_ID."""
    return PromptChatApiContentChoiceAnswer(smarter_message_id=MESSAGE_ID, picks=picks, other=other)


class TestSteps(SmarterTestBase):
    """Test the questions that show each type of step, their texts, and the answers that fit them."""

    def setUp(self):
        super().setUp()
        self.quiz = interview_of("quiz.yaml")
        self.survey = interview_of("survey.yaml")

    def step(self, name: str):
        """A step of the survey, or of the quiz."""
        for interview in (self.survey, self.quiz):
            for each in interview.steps:
                if each["name"] == name:
                    return step_named(interview, name)
        raise KeyError(name)

    def row(self, name: str) -> ContentChoice:
        """An unsaved question that shows a step."""
        choice = content_choice_for(self.step(name), MESSAGE_ID)
        return ContentChoice(
            message_id=MESSAGE_ID,
            kind=choice.kind,
            question=choice.question,
            options=[option.model_dump(mode="json") for option in choice.options],
            min_picks=choice.min_picks,
            max_picks=choice.max_picks,
            allow_other=choice.allow_other,
        )

    def test_questions(self):
        welcome = content_choice_for(self.step("welcome"), MESSAGE_ID)
        self.assertEqual((welcome.kind, welcome.options, welcome.max_picks), ("content", [], 0))
        style = content_choice_for(self.step("style"), MESSAGE_ID)
        self.assertEqual([option.title for option in style.options], ["Option 1", "Option 2"])
        self.assertEqual(style.options[0].content, "A live classroom")
        self.assertEqual((style.kind, style.min_picks, style.max_picks), ("pair", 0, 2))
        topics = content_choice_for(self.step("topics"), MESSAGE_ID)
        self.assertEqual((topics.kind, topics.max_picks, topics.allow_other), ("multiple_choice", 2, True))
        self.assertEqual(topics.options[0].title, "Python")
        experience = content_choice_for(self.step("experience"), MESSAGE_ID)
        self.assertEqual((experience.kind, experience.scale), ("rating", 5))
        self.assertEqual([option.title for option in experience.options], ["1", "2", "3", "4", "5"])
        projects = content_choice_for(self.step("projects"), MESSAGE_ID)
        self.assertEqual((projects.kind, projects.allow_other, projects.options), ("text", True, []))
        self.assertEqual(projects.smarter_message_id, MESSAGE_ID)

    def test_a_step_as_shown(self):
        style = self.step("style")
        # a step that the LLM doesn't fill in is shown as its manifest declares it.
        self.assertIs(step_as_shown(style, self.row("style")), style)
        generate = {"generate": {"instructions": "Offer two styles."}}
        generated = style.model_copy(update=generate)
        row = self.row("style")
        row.question = "Which style?"
        row.options = [{"title": "Option 1", "content": "Video"}, {"title": "Option 2", "content": "Books"}]
        shown = step_as_shown(generated, row)
        self.assertEqual((shown.prompt, shown.options, shown.generate), ("Which style?", ["Video", "Books"], None))
        topics = self.step("topics").model_copy(update=generate)
        row = self.row("topics")
        row.options = [{"title": "Go", "content": ""}, {"title": "Rust", "content": ""}]
        self.assertEqual(step_as_shown(topics, row).options, ["Go", "Rust"])
        welcome = self.step("welcome").model_copy(update=generate)
        row = self.row("welcome")
        row.question = "Hello, Sam."
        shown = step_as_shown(welcome, row)
        self.assertEqual((shown.prompt, shown.options), ("Hello, Sam.", None))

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

    def test_text_for_a_chat_that_shows_questions(self):
        self.assertEqual(step_text(self.step("topics"), shown=True), "What would you like to learn?")

    def test_text_for_any_other_chat(self):
        self.assertIn("1. Python\n2. Databases", step_text(self.step("topics"), shown=False))
        self.assertIn("both or neither", step_text(self.step("style"), shown=False))
        self.assertIn("from 1 to 5", step_text(self.step("experience"), shown=False))
        self.assertIn("continue", step_text(self.step("welcome"), shown=False))
        self.assertEqual(step_text(self.step("projects"), shown=False), "What have you built?")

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

    def test_a_cart_step(self):
        """A cart is one Check out button: the person fills the cart by chatting with the LLM, which reads their words."""
        cart = step_named(interview_of("cart_order.yaml"), "cart")
        question = content_choice_for(cart, MESSAGE_ID)
        self.assertEqual((question.kind, question.min_picks, question.max_picks), ("multiple_choice", 1, 1))
        self.assertEqual([option.title for option in question.options], [CHECK_OUT_TITLE])
        self.assertEqual(step_text(cart, False), f"What would you like to order?\n\n{CART_HINT_TEXT}")
        self.assertIsNone(answer_from_text(cart, MESSAGE_ID, "1"))
        self.assertEqual(answer_summary(cart, [1], ""), "checked out")
        self.assertIn("The user checked out the cart.", answer_for_llm(cart, [1], ""))

    def test_cart_progress(self):
        """The chat gets the cart's lines with their options as text, and its amounts as exact decimal strings."""
        self.assertIsNone(cart_progress(InterviewSession()))
        spec = manifest_spec()
        cart = Cart(currency=spec.currency)
        add_line(cart, spec, margherita("large", ("mushrooms",), quantity=2))
        add_line(cart, spec, cola())
        progress = required(cart_progress(InterviewSession(cart=cart.model_dump(mode="json"))), "progress")
        self.assertEqual((progress.currency, progress.subtotal), ("CAD", "35.50"))
        first = progress.lines[0]
        self.assertEqual(first.options, ["Size: Large", "Extra toppings: Mushrooms"])
        self.assertEqual((first.quantity, first.unit_price, first.total), (2, "16.75", "33.50"))
        self.assertEqual(progress.lines[1].options, [])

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
