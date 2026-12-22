"""Test each step as a question that the chat displays: :mod:`smarter.apps.frontoffice.interview.steps.questions`."""

from smarter.apps.frontoffice.interview.engine import step_named
from smarter.apps.frontoffice.interview.steps import (
    CART_HINT_TEXT,
    CHECK_OUT_TITLE,
    answer_for_llm,
    answer_from_text,
    answer_summary,
    content_choice_for,
    step_as_shown,
    step_text,
)
from smarter.apps.frontoffice.interview.steps.tests.helpers import (
    MESSAGE_ID,
    StepsTestBase,
)
from smarter.apps.frontoffice.interview.tests.helpers import interview_of


class TestQuestions(StepsTestBase):
    """Test the question of each type of step, a step as the person saw it, and a cart step."""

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
