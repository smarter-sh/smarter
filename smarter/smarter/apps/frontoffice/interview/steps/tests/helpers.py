"""
The fixtures of the steps' tests: a survey and a quiz, whose steps have every type, and an answer to a question.

:class:`StepsTestBase` reads both from the test manifests in ``smarter/apps/frontoffice/interview/tests/data/``, unsaved, for
each test. :meth:`StepsTestBase.step` finds a step of either by name, and :meth:`StepsTestBase.row` builds the unsaved
question that shows it. :func:`answer` is an answer to that question, whose message id is :data:`MESSAGE_ID`.
"""

from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiContentChoiceAnswer,
)
from smarter.apps.backoffice.prompt.models import ContentChoice
from smarter.apps.frontoffice.interview.engine import step_named
from smarter.apps.frontoffice.interview.steps import (
    content_choice_for,
)
from smarter.apps.frontoffice.interview.tests.helpers import interview_of
from smarter.lib.unittest.base_classes import SmarterTestBase

MESSAGE_ID = "m1"


def answer(picks: list[int], other: str = "") -> PromptChatApiContentChoiceAnswer:
    """An answer to the message MESSAGE_ID."""
    return PromptChatApiContentChoiceAnswer(smarter_message_id=MESSAGE_ID, picks=picks, other=other)


class StepsTestBase(SmarterTestBase):
    """A survey and a quiz, read from their test manifests."""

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
