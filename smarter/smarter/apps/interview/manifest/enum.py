"""Smarter API Interview Manifest - enumerated datatypes."""

from smarter.lib.manifest.enum import SmarterEnumAbstract


class SAMInterviewMode(SmarterEnumAbstract):
    """
    What an Interview is for.

    - ``survey``: it collects answers. No answer is right or wrong.
    - ``quiz``: it scores the answers, and the person passes or fails.
    """

    SURVEY = "survey"
    QUIZ = "quiz"


class SAMInterviewStepType(SmarterEnumAbstract):
    """
    What a step of an Interview shows or asks.

    - ``content``: text, images or video to read or watch. It asks nothing.
    - ``pair``: two options, of which the person prefers one, both or neither.
    - ``multipleChoice``: a question with a list of options.
    - ``rating``: a question that is answered with a number, from 1 to ``scale``.
    - ``text``: a question that is answered in the person's own words.
    """

    CONTENT = "content"
    PAIR = "pair"
    MULTIPLE_CHOICE = "multipleChoice"
    RATING = "rating"
    TEXT = "text"


class SAMInterviewShowAnswers(SmarterEnumAbstract):
    """
    When a quiz shows the right answers.

    - ``never``: the person sees only their score.
    - ``afterEach``: after each step.
    - ``atEnd``: with the score, at the end.
    """

    NEVER = "never"
    AFTER_EACH = "afterEach"
    AT_END = "atEnd"


class SAMInterviewCondition(SmarterEnumAbstract):
    """
    The answers that a rule's ``when`` can name, besides a step's own options and ratings.

    - ``correct``: the answer earned all of the step's points.
    - ``incorrect``: it earned fewer.
    - ``both`` and ``neither``: the answers of a pair that prefer no option.
    """

    CORRECT = "correct"
    INCORRECT = "incorrect"
    BOTH = "both"
    NEITHER = "neither"
