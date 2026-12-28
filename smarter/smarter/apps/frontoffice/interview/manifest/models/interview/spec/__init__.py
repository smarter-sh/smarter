"""
The ``spec`` section of an Interview manifest.

An Interview is a structured conversation that an LLMClient holds with a person in its chat: a survey, a quiz, or one of
the other modes below. The manifest declares its ``steps``. Smarter chooses each step and keeps the score.

.. code-block:: yaml

    spec:
      mode: quiz              # or survey, or one of the other modes below
      start: lists            # the first step. Defaults to the first one of the list
      quiz:                   # only for mode: quiz
        passingScore: 70      # percent
        showAnswers: atEnd    # or never, afterEach
        maxAttempts: 3        # without it, any number
        requireSignIn: true   # or false, the default
        timeLimitMinutes: 20  # without it, no limit
      steps:
        - name: lists
          type: multipleChoice
          prompt: What does len([1, 2, 3]) return?
          options: ["2", "3", "4"]
          correct: ["3"]
          points: 1
          next:
            - when: correct
              goTo: explain_loop
            - goTo: lists_easier
        - name: lists_easier
          type: multipleChoice
          prompt: Which of these is a list?
          options: ["[1, 2]", "(1, 2)", "{1, 2}"]
          correct: ["[1, 2]"]
        - name: explain_loop
          type: text
          prompt: In your own words, what does a for loop do?
          rubric: Says that it repeats code once for each item.
          points: 2

**The order of the steps.** After a step, Smarter takes the first rule of its ``next`` whose
``when`` matches the answer. A rule without ``when`` always matches. If no rule matches, or the step
has no ``next``, the following step of the list comes next, and the Interview finishes after the last
one. ``goTo: end`` finishes it earlier.

``when`` is an answer, or a list of answers, any of which matches:

- of a ``multipleChoice``, the text of an option;
- of a ``pair``, the text of an option, ``both`` or ``neither``;
- of a ``rating``, a number;
- of a step with points, ``correct`` or ``incorrect``.

Every step must be reachable from ``start``, and no path may lead back to a step that it has passed, so
that every Interview finishes.

**Steps that the LLM fills in.** A ``pair``, a ``multipleChoice`` or a ``content`` step may have ``generate``,
whose ``instructions`` tell the LLM how to fill it in when the person reaches it: a pair's two options, a multiple
choice's options, or a content's text. The LLM uses the LLMClient's model and tools, e.g. a plugin that looks up the
options, and sees the conversation so far, so the step can depend on the person's earlier answers.

.. code-block:: yaml

        - name: pick_course
          type: pair
          prompt: Which of these suits you better?
          generate:
            instructions: >
              Look up two introductory AI courses with stackademy_sql, and offer them as the two
              options, with each course's length, price and description.

The step's own ``options``, or a content's ``prompt``, are what it shows if the LLM fails to fill it in. Without them,
the Interview skips the step. A step with ``generate`` isn't scored, and a rule's ``when`` can't name its options, which
aren't known until it is shown: a pair's rules may name ``both`` and ``neither``.

**Other modes.** Besides ``survey`` and ``quiz``, an Interview can be:

- an ``order``, whose options may have a ``price`` and a ``maxQuantity``, in ``order.currency``. Smarter shows the
  total, asks the person to confirm it, and calls ``submit.tool`` with the order.
- a ``booking``, usually with a ``multipleChoice`` of times that ``generate`` looks up. The person confirms the time,
  and ``submit.tool`` books it. If the tool says the time is taken, Smarter offers fresh times.
- an ``application``, whose ``field`` steps take a typed value (``format``: text, email, phone, date, datetime,
  address, number or url), which Smarter checks. A field's ``validator.tool`` may check it too, e.g. an address
  against a geocoder. ``submit.tool`` receives the record.
- a ``triage``, whose answers lead to an ``outcome`` step: an answer for the person, with a ``route`` for the record.
- an ``attestation``, whose ``attest`` step is a statement that a signed-in person agrees to, and signs with their
  full name. The record keeps the statement, the name, the manifest's version and the time.
- a ``poll``, which each person answers once. ``poll.showResults`` says when they see the totals.
- a ``checklist``, whose ``check`` steps pass, fail or don't apply. A failure needs a note, and the run ends with a
  report of the failures.

.. code-block:: yaml

    spec:
      mode: order
      order:
        currency: USD
      submit:
        tool: place_order       # one of the LLMClient's tools, called with the order as JSON
      steps:
        - name: pizzas
          type: multipleChoice
          prompt: Which pizzas would you like?
          maxPicks: 3
          options:
            - text: Margherita
              price: 12.5
              maxQuantity: 5
            - text: Pepperoni
              price: 14
              maxQuantity: 5
        - name: address
          type: field
          format: address       # sorted into its parts, which the record gives the submit tool
          validator:
            tool: check_address # one of the LLMClient's tools, which may refuse the address or suggest others
          prompt: Where should we deliver it?
"""

from .interview import SAMInterviewSpec
from .option import SAMInterviewSpecOption
from .rules import SAMInterviewSpecRule, SAMInterviewSpecValidator
from .sections import SAMInterviewSpecQuiz
from .step import SAMInterviewSpecStep

__all__ = [
    "SAMInterviewSpec",
    "SAMInterviewSpecOption",
    "SAMInterviewSpecQuiz",
    "SAMInterviewSpecRule",
    "SAMInterviewSpecStep",
    "SAMInterviewSpecValidator",
]
