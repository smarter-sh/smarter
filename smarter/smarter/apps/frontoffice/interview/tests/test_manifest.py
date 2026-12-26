"""Test the Interview Pydantic manifest: :mod:`smarter.apps.frontoffice.interview.manifest.models.interview`."""

from typing import Any, cast

from pydantic import ValidationError

from smarter.apps.frontoffice.interview.manifest.models.interview.graph import (
    find_loop,
    following_steps,
    reachable_steps,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.model import (
    SAMInterview,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpec,
    SAMInterviewSpecQuiz,
    SAMInterviewSpecStep,
)
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.unittest.base_classes import SmarterTestBase

from .helpers import get_manifest

INVALID = (SAMValidationError, ValidationError)


def content(name: str, *rules: dict[str, Any]) -> dict[str, Any]:
    """Return a step that asks nothing, with these rules."""
    return {"name": name, "type": "content", "prompt": name, "next": list(rules)}


def choice(name: str = "color", **fields: Any) -> dict[str, Any]:
    """Return a multiple choice, with fields overridden."""
    return {"name": name, "type": "multipleChoice", "prompt": "Which?", "options": ["red", "green", "blue"], **fields}


class TestInterviewManifest(SmarterTestBase):
    """Test SAMInterview, its spec and its steps."""

    def step(self, **fields: Any) -> SAMInterviewSpecStep:
        """Return a multiple choice step, with fields overridden."""
        return SAMInterviewSpecStep(**choice(**fields))

    def survey(self, *steps: dict[str, Any], **fields: Any) -> SAMInterviewSpec:
        """Return the spec of a survey with these steps."""
        return SAMInterviewSpec(**{"mode": "survey", "steps": list(steps), **fields})

    def quiz(self, *steps: dict[str, Any], **fields: Any) -> SAMInterviewSpec:
        """Return the spec of a quiz with these steps."""
        return SAMInterviewSpec(**{"mode": "quiz", "steps": list(steps), **fields})

    def quiz_rules(self, spec: SAMInterviewSpec) -> SAMInterviewSpecQuiz:
        """Return the rules of a quiz, which a quiz's spec always has in these tests."""
        self.assertIsNotNone(spec.quiz)
        return cast(SAMInterviewSpecQuiz, spec.quiz)

    def assertStepInvalid(self, message: str, **fields: Any) -> None:
        """Assert that a step is refused, with an error that has this message."""
        with self.assertRaisesRegex(INVALID, message):
            self.step(**fields)

    def assertSurveyInvalid(self, message: str, *steps: dict[str, Any], **fields: Any) -> None:
        """Assert that a survey is refused, with an error that has this message."""
        with self.assertRaisesRegex(INVALID, message):
            self.survey(*steps, **fields)

    def test_quiz(self):
        """Test a quiz with a branch, and its points."""
        spec = get_manifest("quiz.yaml").spec
        self.assertEqual(spec.first_step, "lists")
        self.assertEqual(self.quiz_rules(spec).maxAttempts, 3)
        self.assertEqual([step.score for step in spec.steps], [1, 1, 2])
        self.assertEqual(
            following_steps(spec.steps),
            {"lists": ["explain_loop", "lists_easier"], "lists_easier": ["explain_loop"], "explain_loop": []},
        )

    def test_survey(self):
        """Test a survey with a step of each type, which starts with the first one."""
        spec = get_manifest("survey.yaml").spec
        self.assertEqual(spec.first_step, "welcome")
        self.assertIsNone(spec.quiz)
        self.assertEqual({step.score for step in spec.steps}, {0})
        self.assertEqual(spec.steps[3].next[0].when, ["1", "2"])
        self.assertEqual(spec.steps[3].highest_rating, 5)

    def test_round_trip(self):
        """Test that a dumped manifest is a valid one, with the same content."""
        for filename in ("quiz.yaml", "survey.yaml"):
            with self.subTest(filename=filename):
                manifest = get_manifest(filename)
                dumped = manifest.model_dump(mode="json")
                self.assertEqual(SAMInterview(**dumped).model_dump(mode="json"), dumped)

    def test_quiz_defaults(self):
        """Test the rules of a quiz that has no quiz section's values."""
        spec = self.quiz(choice(correct="red"), quiz={})
        rules = self.quiz_rules(spec)
        self.assertEqual(rules.passingScore, 70)
        self.assertEqual(rules.showAnswers, "atEnd")
        self.assertIsNone(rules.maxAttempts)
        self.assertFalse(rules.requireSignIn)
        self.assertIsNone(rules.timeLimitMinutes)
        self.assertEqual(spec.steps[0].score, 1)

    def test_mode(self):
        """Test that a quiz scores something, and a survey nothing."""
        with self.assertRaisesRegex(INVALID, "a quiz needs at least one step"):
            self.quiz(choice())
        self.assertSurveyInvalid("only for mode: quiz", choice(correct=["red"]))
        self.assertSurveyInvalid("only for mode: quiz", choice(), quiz={"passingScore": 50})
        self.assertSurveyInvalid("mode", choice(), mode="exam")

    def test_unknown_fields(self):
        """Test that a misspelled field is refused, at every level."""
        self.assertSurveyInvalid("purpose", choice(), purpose="color")
        self.assertStepInvalid("answer", answer=["red"])
        self.assertStepInvalid("condition", next=[{"condition": "red", "goTo": "end"}])
        with self.assertRaisesRegex(INVALID, "minimumScore"):
            self.quiz(choice(correct=["red"]), quiz={"minimumScore": 1})

    def test_names(self):
        """Test that a step's name is snake_case, unique and not reserved."""
        self.assertStepInvalid("snake_case", name="First Question")
        self.assertStepInvalid("reserved", name="end")
        self.assertSurveyInvalid("more than one step is named a", content("a"), content("a"))

    def test_options(self):
        """Test the number and the texts of the options."""
        self.assertStepInvalid("2 to 10 options", options=["red"])
        self.assertStepInvalid("2 to 10 options", options=None)
        self.assertStepInvalid("2 to 10 options", options=[str(number) for number in range(11)])
        self.assertStepInvalid("differ", options=["red", " red "])
        self.assertStepInvalid("blank", options=["red", " "])
        self.assertStepInvalid("longer than 200", options=["red", "x" * 201])
        # a pair's options are shown in full, so they may be longer.
        self.assertStepInvalid("longer than 2000", type="pair", options=["red", "x" * 2001])
        self.assertEqual(len(self.step(type="pair", options=["red", "x" * 2000]).options or []), 2)
        self.assertStepInvalid("meaning of its own", options=["both", "red"])
        self.assertStepInvalid("exactly 2", type="pair")
        self.assertEqual(self.step(options=[2, 3.5]).options, ["2", "3.5"])

    def test_yaml_booleans(self):
        """Test that yes and no without quotes, which YAML reads as booleans, are refused."""
        self.assertStepInvalid("put quotes", options=[True, False])
        self.assertStepInvalid("put quotes", next=[{"when": True, "goTo": "end"}])

    def test_correct(self):
        """Test that the right options are options, and how many the person may pick."""
        self.assertEqual(self.step(correct=["red"]).most_picks, 1)
        self.assertEqual(self.step(correct=["red", "blue"]).most_picks, 3)
        self.assertEqual(self.step(maxPicks=2).most_picks, 2)
        self.assertStepInvalid("'pink' is not one of its options", correct=["pink"])
        self.assertStepInvalid("at least one option", correct=[])
        self.assertStepInvalid("more than the number of options", maxPicks=4)
        self.assertStepInvalid("fewer than the number of correct", correct=["red", "blue"], maxPicks=1)

    def test_fields_of_type(self):
        """Test that a step refuses the fields of other types."""
        self.assertStepInvalid("rubric is only for text", rubric="Says red.")
        self.assertStepInvalid("scale is only for rating", scale=3)
        self.assertStepInvalid("options is only for pair and multipleChoice", type="text")
        self.assertStepInvalid("points need correct", points=2)

    def test_when(self):
        """Test that a rule names answers that its step can have."""
        self.assertStepInvalid("'pink' is not an answer", next=[{"when": "pink", "goTo": "end"}])
        self.assertStepInvalid("'correct' is not an answer", next=[{"when": "correct", "goTo": "end"}])
        self.assertStepInvalid("at least one answer", next=[{"when": [], "goTo": "end"}])
        self.assertStepInvalid("never apply", next=[{"goTo": "end"}, {"when": "red", "goTo": "end"}])
        rating = {"name": "stars", "type": "rating", "prompt": "How many?", "scale": 3}
        self.survey({**rating, "next": [{"when": 3, "goTo": "end"}]})
        self.assertSurveyInvalid("'4' is not an answer", {**rating, "next": [{"when": 4, "goTo": "end"}]})
        self.assertSurveyInvalid("leave when out", content("a", {"when": "red", "goTo": "end"}))
        pair = {"name": "two", "type": "pair", "prompt": "Which?", "options": ["red", "blue"]}
        self.survey({**pair, "next": [{"when": ["both", "neither"], "goTo": "end"}]}, content("more"))

    def test_generate(self):
        """Test the steps that the LLM fills in, which have no options of their own, or have them for a failure."""
        generate = {"instructions": "Look two courses up."}
        pair = {"name": "two", "type": "pair", "prompt": "Which?", "generate": generate}
        step = SAMInterviewSpecStep(**pair)
        self.assertIsNone(step.options)
        self.assertEqual(step.possible_answers(), ["both", "neither"])
        self.survey({**pair, "next": [{"when": "neither", "goTo": "end"}]}, content("more"))
        self.assertSurveyInvalid("'red' is not an answer", {**pair, "next": [{"when": "red", "goTo": "end"}]})
        # its own options are what it shows if the LLM fails, so they are checked, but rules can't name them.
        with_options = SAMInterviewSpecStep(**{**pair, "options": ["red", "blue"]})
        self.assertNotIn("red", with_options.possible_answers())
        self.assertStepInvalid("a pair has exactly 2 options", type="pair", options=["red"], generate=generate)
        self.assertStepInvalid("'red' is not an answer", generate=generate, next=[{"when": "red", "goTo": "end"}])
        self.step(options=None, generate=generate, maxPicks=3)
        self.assertStepInvalid("maxPicks is more than 10", options=None, generate=generate, maxPicks=11)
        SAMInterviewSpecStep(**{**content("welcome"), "generate": generate})
        self.assertStepInvalid("generate is only for", type="rating", options=None, generate=generate)
        self.assertStepInvalid("generate is not for a scored step", correct=["red"], generate=generate)
        self.assertStepInvalid("generate.instructions", options=None, generate={"instructions": ""})
        self.assertStepInvalid("Extra inputs", options=None, generate={"instructions": "x", "model": "gpt"})

    def test_unknown_step(self):
        """Test that start and goTo name steps."""
        self.assertSurveyInvalid("start: there is no step named nope", content("a"), start="nope")
        self.assertSurveyInvalid("step a: next: goTo: there is no step named nope", content("a", {"goTo": "nope"}))

    def test_loops(self):
        """Test that a path that leads back to one of its steps is refused, and named."""
        self.assertSurveyInvalid("a -> a is a loop", content("a", {"goTo": "a"}))
        self.assertSurveyInvalid("b -> c -> b is a loop", content("a"), content("b"), content("c", {"goTo": "b"}))
        # a step that leads to a loop isn't a part of it, and a path that forks and joins isn't one.
        self.assertEqual(find_loop({"a": ["b"], "b": ["c"], "c": ["b"]}), ["b", "c", "b"])
        self.assertEqual(find_loop({"a": ["b", "c"], "b": ["c"], "c": []}), [])

    def test_unreachable(self):
        """Test that a step that no path leads to is refused."""
        steps = [content("a", {"goTo": "c"}), content("b"), content("c")]
        self.assertSurveyInvalid("no path from a leads to b", *steps)
        self.assertSurveyInvalid("no path from b leads to a", content("a"), content("b"), start="b")
        self.assertEqual(reachable_steps({"a": ["c"], "b": ["c"], "c": []}, "a"), {"a", "c"})

    def test_rules_that_name_every_answer(self):
        """Test that the following step of the list is out of reach when the rules name every answer."""
        every_color = [{"when": ["red", "green"], "goTo": "end"}, {"when": "blue", "goTo": "end"}]
        self.assertSurveyInvalid("leads to more", choice(next=every_color), content("more"))
        self.survey(choice(next=every_color[:1]), content("more"))
        # an answer in the person's own words is none of them.
        self.survey(choice(next=every_color, allowOther=True), content("more"))
        right_or_wrong = [{"when": "correct", "goTo": "end"}, {"when": "incorrect", "goTo": "end"}]
        with self.assertRaisesRegex(INVALID, "leads to more"):
            self.quiz(choice(correct=["red"], next=right_or_wrong), content("more"))

    def test_no_rules(self):
        """Test that a next without a value is no rules."""
        self.assertEqual(self.step(next=None).next, [])
