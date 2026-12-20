Smarter Interview
=================

Overview
--------

A **Smarter Interview** is a survey or a quiz that an :doc:`LLMClient <smarter-llmclient>` holds with each person
in its chat, before the chat is handed over to the LLM. A university can check the Python skills that a course
requires, a training team can quiz employees at the end of a module, and an admissions office can ask each applicant
the same questions in the same order.

An LLM can be told to run a quiz in its system prompt, and it will do a creditable job, but it decides for itself which
question comes next, whether an answer is right, and what the score is, and it decides a little differently each time.
That's fine for a conversation and fatal for an assessment, whose results mean something only when every person meets
the same rules. So an Interview takes those decisions away from the LLM. Its manifest declares the steps, the rules
that choose the next one, the right answers and the points, and Smarter follows them, step by step, and keeps the
score. The LLM is called only for the two jobs that need it: grading an answer that the person wrote in their own
words, against the manifest's rubric, and filling in a step whose content can't be known in advance, such as two
courses that match the person's earlier answers (see `Steps That the LLM Fills In`_).

How It Works
------------

An Interview is a Smarter resource, defined by a YAML manifest, and managed with the ``smarter`` CLI:

.. code-block:: console

   smarter apply -f course-finder.yaml
   smarter get interviews
   smarter describe interview course_finder
   smarter delete interview course_finder

An LLMClient holds an Interview by naming it in its manifest's ``spec.config.interview``. The name resolves to the
user's own Interview first, and otherwise to one shared with them.

.. code-block:: yaml

   spec:
     config:
       interview: course_finder

The Interview starts with the first message of each chat session. From then on, Smarter answers every message itself:
it saves the answer to the step that waits, chooses the step that follows, and replies with it. Smarter Chat shows
each step as a question with buttons, a rating, or a box for a written answer, with a progress bar under the chat's
header. A client that doesn't show questions, such as a script that calls the chat's API, gets each step as text
with numbered options, answered in words.

Once the Interview is over, the chat is the LLMClient's ordinary chat. The LLM reads the steps, the answers and the
result in the conversation, so it can pick up where the Interview left off, for example to recommend a course. In a
survey, a message that answers nothing, such as a question about one of the options, goes to the LLM right away, and
the step still waits for its answer. A quiz asks for the answer again.

The Manifest
------------

This survey helps a prospective student at Stackademy, the example university of Smarter's courses, choose a first
course:

.. code-block:: yaml

   apiVersion: smarter.sh/v1
   kind: Interview
   metadata:
     name: course_finder
     description: Asks what a prospective student wants to learn.
     version: 1.0.0
   spec:
     mode: survey
     steps:
       - name: welcome
         type: content
         prompt: A few questions will help us to suggest a course.
       - name: style
         type: pair
         prompt: Which one appeals to you more?
         options: [A live classroom, A course at my own pace]
       - name: topics
         type: multipleChoice
         prompt: What would you like to learn?
         options: [Python, Databases, Prompt engineering]
         maxPicks: 2
         allowOther: true
       - name: experience
         type: rating
         prompt: How much programming have you done?
         next:
           - when: [1, 2]
             goTo: end
       - name: projects
         type: text
         prompt: What have you built?

``spec.mode`` is ``survey`` or ``quiz``, and ``spec.start`` names the first step, which is the first one of the list
by default. Each step has a ``name``, a ``type`` and a ``prompt``, which is its question, or the text that a ``content``
step shows. Prompts and options are Markdown, so a step can show an image or a link.

Steps
~~~~~

Each type of step asks for a different kind of answer:

- ``content`` shows text, images or video, and asks nothing. The person continues when they've read it.
- ``pair`` shows two ``options`` side by side, and the person prefers one, both or neither. Each option may be up to
  2,000 characters, enough for a paragraph or an image with a caption.
- ``multipleChoice`` lists 2 to 10 ``options``, of up to 200 characters each. ``maxPicks`` lets the person pick more
  than one, and ``allowOther: true`` lets them write an answer of their own.
- ``rating`` asks for a number from 1 to ``scale``, which is 5 by default and at most 10.
- ``text`` asks for an answer in the person's own words.

The Order of the Steps
~~~~~~~~~~~~~~~~~~~~~~

Each step's ``next`` is a list of rules. After the person answers, Smarter takes the first rule whose ``when`` matches
the answer, and goes to the step that its ``goTo`` names, or finishes the Interview at ``goTo: end``. A rule without
``when`` matches every answer. When no rule matches, the next step in the list follows, and the Interview finishes
after the last one. In the survey above, a person who rates their programming 1 or 2 finishes early, because the last
question is about what they've built.

``when`` names one answer, or a list of answers, any of which matches: an option's text, a pair's ``both`` or
``neither``, a rating's number, or, for a scored step, ``correct`` or ``incorrect``. Every step must be reachable from
the first one, and no path may lead back to a step that it has passed, so every Interview finishes. ``smarter apply``
refuses a manifest that breaks either rule, or a rule that names an answer that its step can't have.

Quizzes
-------

A quiz scores its answers. A ``multipleChoice`` step is scored when it lists its ``correct`` options, and a ``text``
step when it has a ``rubric``, against which the LLM grades the answer. ``points`` says what a step is worth, 1 by
default. A ``when: incorrect`` rule can send a person who got a question wrong to an easier one, so that the quiz
adapts to them.

.. code-block:: yaml

   spec:
     mode: quiz
     quiz:
       passingScore: 70      # percent of the points
       showAnswers: atEnd    # or afterEach, or never
       maxAttempts: 3        # without it, any number
       timeLimitMinutes: 20  # without it, no limit
     steps:
       - name: lists
         type: multipleChoice
         prompt: What does len([1, 2, 3]) return?
         options: ["2", "3", "4"]
         correct: ["3"]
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

At the end, the person sees their score, whether they passed, and, unless ``showAnswers`` is ``never``, the right
answers. ``maxAttempts`` counts the attempts of each signed-in person, and an anonymous person can start the quiz again
in a new chat session. When ``timeLimitMinutes`` runs out, the next message ends the quiz: the step that waited scores
nothing, and the score counts only the steps that the person was asked. The tokens of the LLM's grading are charged to the chat's prompt, as an ordinary reply's are.

Steps That the LLM Fills In
---------------------------

Some steps depend on what only the LLMClient's tools know. A course finder should offer courses that exist this term
and suit what the person has said so far, and those live in a database, where the manifest can't reach them. A ``pair``, a ``multipleChoice`` or a
``content`` step may therefore have ``generate``, whose ``instructions`` tell the LLM how to fill the step in when the
person reaches it:

.. code-block:: yaml

   - name: pick_course
     type: pair
     prompt: Which of these suits you better?
     generate:
       instructions: >
         Look up two introductory courses with stackademy_sql that cover the topics that the
         person chose, and offer them as the two options, with each course's cost and description.
     next:
       - when: neither
         goTo: more_topics

The LLM fills in what the type of step needs: a pair's two options, a multiple choice's options, or a content step's
text, which replaces its ``prompt``. It works with the LLMClient's model and tools, its plugins, MCP servers,
extensions and Vectorsearches, and it reads the conversation so far, so the step can depend on the person's earlier
answers. Here the LLM calls the Stackademy plugin with the topics that the person picked, reads the courses that it
returns, and writes them as the two options. The manifest keeps the structure: the step's place in the Interview, its
question and its rules are still the manifest's own.

The LLM may call tools for as many rounds as the platform allows an ordinary prompt, and must then fill the step in.
What it writes is checked as a manifest's own options are: a pair has exactly two, a multiple choice two to ten, all
different from one another and within the same lengths. The LLMClient's :doc:`Guardrails <smarter-guardrail>` screen
it too, the arguments of each tool call before it runs and the filled-in step before the person sees it, so a
Guardrail that redacts personal data or blocks off-topic content applies to a generated step as it does to any
reply.

**When the LLM fails.** The LLM can fail to fill a step in: the provider is down, the tool returns nothing useful, or
what it writes doesn't fit the step. Then the step shows its own ``options``, or a content step its own ``prompt``,
so that declaring them gives every generated step a fallback:

.. code-block:: yaml

   - name: topics
     type: multipleChoice
     prompt: What would you like to learn next?
     options: [Python, Databases]
     generate:
       instructions: Offer the topics of the courses that follow the course that the person chose.

Smarter skips a ``pair`` or ``multipleChoice`` step that declares no options, and the Interview goes on as though
the person had picked nothing: a rule without ``when`` applies, or else the next step of the list.

Three rules follow from options that aren't known until the step is shown:

- **A generated step isn't scored.** It may not have ``correct``, a ``rubric`` or ``points``, because the LLM would
  be choosing its own right answers. Use ``generate`` in surveys, and in a quiz's unscored steps.
- **Its rules can't name its options.** A rule's ``when`` may name a pair's ``both`` or ``neither``, and a rule
  without ``when`` applies to every answer, but an option's text can't be checked when the manifest is applied.
- **Its options don't change.** Smarter saves the options that a step showed with the person's answer, and reads the
  answer against them. A step that is asked again shows the same options, and the Interview's results record what
  each person was actually offered.

The tokens of every request that fills a step in are charged to the chat's prompt, as the grading of a quiz's answers
is.

Following a Run in the Workbench
--------------------------------

In sandbox mode, the :doc:`Prompt Engineer's Workbench </smarter-framework/smarter-chat>` shows a note for every step
of a run, in a style of its own: when the Interview started, which step Smarter asked, the answer that it saved and
what it was worth, how the LLM graded a written answer, which rule chose the next step, and how the Interview ended.
A generated step adds a note that says which tools the LLM called and how many tokens it used, or why it failed and
whether the step showed its own options or was skipped. The notes are for the prompt engineer alone: Smarter keeps them out
of the LLM's requests, and out of the chat that the person taking the Interview sees.

Technical Reference
-------------------

.. toctree::
   :maxdepth: 1

   interview/engine
   interview/generation
   interview/manifest
   interview/models
   interview/notes
   interview/steps
