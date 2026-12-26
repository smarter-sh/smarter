ADR-056: The Harness Is a Django App of Its Own
===============================================

Status
------
Accepted.

Context
-------
The harness runs every prompt, for every LLM provider (:doc:`ADR-045 <045-harness-base-class>`). It prepares the requests,
offers the LLM its tools, runs the tool calls, applies guardrails and budgets, compacts long conversations, and records and
charges the result. It grew inside the Provider app, because it began as the code that called a provider's API.

The Provider app now has two unrelated responsibilities. One is a resource: the providers, their models, prices and API keys,
and the checks that keep them working. The other is the harness and its support code, about 15,700 of the app's 26,000 lines
of Python, not counting tests. The two change for different reasons, and the harness's place in the tree hides it five folders
deep, at ``provider/services/text_completion/lib/harness``.

The arrangement also hides the direction of the dependencies. The harness uses the Prompt, LLMTool, Guardrail and Provider
apps, so it sits above all of them, while Guardrail, LLMTool and Visitor use the Provider app for its clients and message
types. As one app, Provider is both above and below its neighbors, and an import cycle is avoided only by importing inside
functions. The harness also imports two front-office apps, Interview and LLMClient, although the back office must not import
the front office (:doc:`ADR-041 <041-packageable-core>`).

Decision
--------
1. **The harness is the app** ``smarter.apps.backoffice.harness``, with the label ``harness``. It has no models, no
   migrations and no SAM kind. It is an app, rather than a package in ``smarter/lib``, because it imports other apps, which
   ``lib`` never does.

2. **The Provider app keeps the provider.** That is the resource itself, the translation of a request into each provider's own
   API (``ProviderApi`` and its implementations), and the types that describe a conversation: the message thread, the internal
   keys and the contracts. Other apps use these without running a prompt.

3. **Imports go one way.** The harness imports Provider, and Provider never imports the harness. LLMTool, Guardrail and
   Visitor don't import it either: a toolkit reaches the prompt that runs it through ``ToolkitHost``
   (:doc:`ADR-050 <050-toolkits>`).

4. **The harness imports no front-office app**, type annotations included.

   - The code that runs an Interview inside a prompt moves to the Interview app. The harness declares a protocol with the
     moments at which it consults an Interview, and loads the implementation by its dotted path, as it loads a toolkit. The
     Interview's code receives the harness as an argument, instead of being one of its base classes.
   - What the harness needs to know about an LLMClient, such as its compaction settings, it asks the prompt's LLMClient,
     through that object's methods.

5. **The old paths are not kept.** Every import, test and documentation page changes to the new path in the same commit as the
   move. No published API, manifest, Celery task name or database table contains the path.

6. **The harness owns its signals.** ``smarter.apps.backoffice.harness.signals`` holds every signal that the harness sends, and
   ``harness/receivers.py`` the receivers that log them. They were defined in the Prompt and Provider apps, which never send
   them. ``interview_turn_answered`` moves to the Interview app, which sends it. An app that follows a prompt, as the Prompt app's
   progress events do, imports the signals module alone. Six signals are added, for steps that announced nothing:
   ``prompt_prepared``, ``prompt_answered_locally``, ``prompt_paused``, ``prompt_resumed``, ``llm_tool_round_started`` and
   ``llm_tool_round_finished``.

7. **The Orchestrator's vocabulary stays as it is.** An Orchestrator's manifest calls its member LLMClients ``harnesses``. That
   is a public contract, so it isn't renamed, and the documentation of each says which one it means.

8. **Guard tests hold the rules**: the harness imports no front-office app, and Provider, LLMTool, Guardrail and Visitor don't
   import the harness.

Alternatives Considered
-----------------------
- **Leave the harness in Provider, and only cut its front-office imports.** Rejected: that repairs one rule and leaves an app
  with two responsibilities, in which nothing prevents the provider's own code from depending on the harness.
- **Move it into the Prompt app.** Rejected: Prompt holds the history of conversations, which the api, the reports and the
  visitor's pages read. Those would then load the harness to list a conversation.
- **A package on PyPI.** Rejected for now: the harness depends on about ten of the platform's apps. An app with explicit, tested
  dependencies is the first step in any case.
- **Leave modules at the old paths that re-export the new ones.** Rejected: nothing outside this repository imports these
  modules, and two paths for one class defeat a test's patches.

Consequences
------------
**Positive:**

- Each app has one responsibility, and the harness is where a new contributor looks for it.
- The dependencies are explicit, and tests enforce them.
- The Interview's rules and the code that runs them are in one app.
- A receiver can follow a prompt from its start to its end with the signals of one module.

**Negative:**

- A Django app that receives a signal that moved, e.g. ``prompt_finished``, must import it from its new module.
- The move changes the import path in more than 200 files, most of them tests and documentation, so branches that are open at
  the time conflict with it.
- ``git log`` needs ``--follow`` to show a moved file's earlier history.
- The dotted path of the Interview's implementation is a string, which no type checker verifies. A test loads it.

Related ADRs
------------
- :doc:`ADR-033: Don't Repeat Yourself <033-dry>`
- :doc:`ADR-041: A Core That Can Be Packaged on Its Own <041-packageable-core>`, whose direction of imports this applies
- :doc:`ADR-045: One Prompt Lifecycle, and a Thin Translation for Each Provider's API <045-harness-base-class>`
- :doc:`ADR-050: Every Kind of Tool Is a Toolkit, and a Harness Holds No Tool Policy <050-toolkits>`, whose loaders this follows
- :doc:`ADR-051: A Prompt Compacts Its Conversation, and Its History Keeps Every Message <051-compaction>`
