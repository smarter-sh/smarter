Smarter Orchestrator
=====================

Overview
--------

The Smarter Orchestrator app provides a standardized interface for coordinating
multiple LLMClients (Harnesses) toward a shared agentic objective.

.. image:: /_static/resources/orchestrator.svg
   :alt: sequential: One after another. Each works on the last one's answer. parallel: All at once. Each answers the
         same request. supervisor: One leads the others. It plans the work and hands it out. router: An LLM chooses.
         It reads the request and picks one. semantic_router: Your examples choose. The nearest in meaning wins.
         summarizer: And one sums up. It may follow any of the five. Every step of a run is recorded.
   :width: 100%
   :class: img-bottom-margin

Rather than hard-coding the control flow for each multi-model workflow, the
Orchestrator lets an Account administrator declare which LLMClients participate,
what role each one plays, and which coordination strategy governs their
interaction — sequential hand-offs, parallel fan-out, a supervisor delegating to
workers, a router that an LLM or an objective's meaning decides, or a
voting/debate pattern for consensus. This allows prompts and engineering loops
to treat a multi-agent workflow as a single managed resource, while Smarter
remains responsible for sequencing, authorization, auditing, and execution
management. By separating orchestration logic from the individual LLMClients it
coordinates, the Orchestrator enables new agentic patterns to be composed or
reconfigured without modifying the LLMClients themselves.

The Orchestrator operates as a coordination layer between Smarter and the
LLMClients (Harnesses) attached to it. Each Harness's participation is tracked
independently of the LLMClient itself — its role, execution order, active
status, and any per-membership configuration overrides — so the same LLMClient
can serve different purposes across different Orchestrators. When an
Orchestrator is invoked against a concrete objective, that attempt is recorded
as an OrchestrationRun, with each individual LLMClient invocation captured as
an OrchestrationStep referencing the underlying LLMClient execution record.
This gives administrators a complete, ordered trace of how a run arrived at
its result — or where it failed — without duplicating data already tracked
by the LLMClient layer. Every invocation is executed through Smarter's
existing security, logging, charging, and orchestrator infrastructure, ensuring
that orchestrated workflows remain subject to the same governance and
operational controls as any single-model interaction.

The Smarter Orchestrator app is included in v0.X.Y and later. It enables
Account administrators to configure and manage Orchestrators — their
coordination strategy, member Harnesses, and iteration limits — through the
Smarter administration interface or a declarative Smarter API Manifest (SAM),
eliminating the need to hand-write orchestration logic or distribute
multi-agent control flow across individual applications.

Harnesses in other accounts
---------------------------

A harness names its LLMClient by ``llmClientName``. Without an ``accountNumber``, Smarter uses the nearest LLMClient
of that name in the Orchestrator owner's account tree: the owner's own, else their account's, else that of an
account that shares with theirs. With ``accountNumber``, it uses that account's LLMClient, which the owner must be
able to read, e.g. as a member of the account. So an organization's executives can combine the assistants of their
departments, each of which stays in its department's account:

.. code-block:: yaml

    spec:
      config:
        strategy: parallel
        harnesses:
          - llmClientName: stackademy_hr_assistant
            accountNumber: "2718-2818-0002"
          - llmClientName: stackademy_accounting_assistant
            accountNumber: "2718-2818-0003"
          - llmClientName: stackademy_board_pack
            role: summarizer
            config:
              instructions: Write the board pack's one page from these answers.

Routing by Meaning
------------------

The ``semantic_router`` strategy sends each objective to the one LLMClient that it is about, without asking an LLM to
choose. You give each harness a few example prompts, its ``utterances``, and Smarter compares the objective with them
by meaning, with embeddings. Choosing takes one short embeddings call, so it is much faster and cheaper than the
``router`` strategy, and the same objective always goes to the same LLMClient. Use ``router`` when the choice needs
reasoning that examples can't show.

.. code-block:: yaml

    spec:
      config:
        strategy: semantic_router
        harnesses:
          - llmClientName: billing_assistant
            config:
              utterances:
                - Why was I charged twice this month?
                - How do I update my credit card?
                - I need a refund for my last invoice.
          - llmClientName: technical_assistant
            config:
              threshold: 0.4
              utterances:
                - The app crashes when I open it.
                - I can't log in to my account.
          - llmClientName: general_assistant
            config:
              fallback: true

- ``utterances``: up to 50 prompts that the LLMClient should answer. Write them as your users would, and make them
  differ from each other.
- ``threshold``: how similar, from 0 to 1, an objective must be to one of them. The default, 0.3, suits most routes:
  a request on the same subject in other words usually scores 0.35 or more, and an unrelated one less than 0.25.
  Raise it if a route takes objectives that it shouldn't.
- ``fallback``: ``true`` for the one harness that answers the objectives that match no route. Without one, the run of
  such an objective fails, and its error gives the highest similarity.

Every active harness but the ``summarizer`` needs ``utterances`` or ``fallback``. The embeddings come from the
``openai`` Provider. Their tokens are charged to the Orchestrator, its owner and the owner's account, and the
Smarter Journal keeps each choice, with every route's score.

Running an Orchestrator
-----------------------

A run is an attempt at an objective. ``POST /api/v1/orchestrators/<id>/runs/`` with ``{"objective": "..."}`` starts
one, and answers ``202`` with the run, ``pending``. The platform executes it in the background, so poll
``GET /api/v1/orchestrators/<id>/runs/<run_id>/`` until its status is ``succeeded``, ``failed``, ``cancelled`` or
``max_iterations_exceeded``. The run lists its steps, and, once it succeeded, its ``result``.

- **Strategies.** ``sequential`` calls every active harness but the summarizer, in ``executionOrder``, and gives each
  the objective and every answer before it. ``parallel`` gives each only the objective. In ``router``, a harness
  with the role ``router`` reads the objective and the other harnesses' names and descriptions, and chooses the
  one that answers. In ``semantic_router``, the harness whose example prompts mean most nearly what the objective
  does answers (see `Routing by Meaning`_). In ``supervisor``, a harness with the role ``planner`` writes a plan for the others, and
  reads what they answer, until it gives the result (see `Supervising a Plan`_). Router and planner reply in JSON, which Smarter asks them for,
  so give their LLMClients no tools of their own, or they may answer the objective themselves. After any strategy,
  a ``summarizer`` harness, if there is one, answers last, from every answer. A harness's ``config.instructions``
  ends the messages that it receives. ``voting`` and ``debate`` can't run yet, and their runs are refused.
- **Each step is a prompt** of its LLMClient, as its owner, in its session for the run, one per harness, so that a
  harness asked twice remembers the first time: its tools, guardrails and
  budgets apply, and its tokens are charged to it. A department's assistant reads its department's records, and its
  department pays for it. The user who started the run is each step's acting user, whom MCP servers learn of.
- **Who may run it.** Any user who may read the Orchestrator, and every one of its harness LLMClients. A user who
  may not read one of them is refused with ``403``, so an Orchestrator is never a way into an account that the user
  doesn't belong to. Only the user who started a run, or a superuser, may read it.
- **Limits.** ``maxIterations`` bounds the steps of a run. A budget that has run out fails the step that it would
  charge. A failed step ends a ``sequential`` run; in a ``parallel`` run, the summarizer is told which harness
  failed.
- **Signals.** A run sends a Django signal when it is queued, when a worker starts it, after each step, when it
  waits for an answer, and when it finishes: ``orchestration_run_queued``, ``orchestration_run_started``,
  ``orchestration_step_started``, ``orchestration_step_succeeded`` or ``orchestration_step_failed`` for each LLMClient that is called,
  ``orchestration_run_waiting``, ``orchestration_run_answered`` and ``orchestration_run_finished`` (see :doc:`orchestrator/signals`). Code that must react to a run, e.g. to notify the
  user who started it, receives them instead of polling the run's status.

Supervising a Plan
~~~~~~~~~~~~~~~~~~

The planner of a ``supervisor`` run divides the objective into steps. Each names the LLMClient that does it, what to ask it, and
the steps that it builds on, whose answers it receives. Steps that build on no unfinished one run at the same time, up to three
at once. When all of them have ended, the planner reads the answers, and either plans what is left or gives the result. A step
that fails doesn't end the run: the planner is told why, and may plan around it.

The run's ``plan``, in the api's answer, has each step with its status (``planned``, ``running``, ``succeeded``, ``failed`` or
``cancelled``), so a client can show how far the work is.

A run that a conversation started, as :doc:`App Builder </smarter-framework/smarter-app-builder>` starts its team's, can do three
things more. Its planner may ask the person a ``question``. The run is then ``waiting``, holds no worker, and goes on once the
person answers, whether that is a minute or a week later. The conversation's LLMClient tells the person when
the run asks something and when it ends, as soon as it isn't answering another message. And the run's tokens are charged to the
person who started it.

A run that is cancelled starts no other step, and the answer of a step that is under way is dropped. A run whose worker died, e.g.
because its pod was replaced, is marked ``failed`` by a task that looks for such runs every ten minutes.

:doc:`ADR-037 <../adr/037-orchestration-runtime>` records the design.

.. seealso::

    - :doc:`Smarter Installation Guide <../smarter-platform/installation>`
    - :doc:`OpenAI Getting Started Guide <../smarter-framework/guides/openai-api-getting-started-guide>`

Technical Reference
-------------------

.. toctree::
   :maxdepth: 1

   orchestrator/api
   orchestrator/const
   orchestrator/management
   orchestrator/manifest
   orchestrator/models
   orchestrator/runtime
   orchestrator/semantic_router
   orchestrator/serializers
   orchestrator/signals
   orchestrator/supervisor
   orchestrator/tasks
   orchestrator/views
