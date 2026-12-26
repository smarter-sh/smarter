ADR-050: Every Kind of Tool Is a Toolkit, and a Harness Holds No Tool Policy
=============================================================================

Status
------
Accepted.

Context
-------
An LLMClient's tools come from many places: its plugins, MCP servers, Extensions and Vectorsearches, an order
Interview's cart, the memory of a visitor, and the built-in action, media and agent tools. Each kind once had its own
attribute on the harness, its own loader inside the harness, and its own branch in five ``if`` chains: which kind runs
a call, the name that people see, which budget applies, whether the answer may be cached, and whether a person must
agree first. Every new kind of tool meant editing all of them, and a missed branch failed silently: the tool still ran,
charged to nothing, or cached when it shouldn't be. The harness also imported the apps of every kind, frontoffice's
included, only to ask whether a function was theirs. A second harness, such as Anthropic's (ADR-045), would have had to
copy all of it, and two copies of budget and cache rules drift apart.

Decision
--------
1. **A toolkit answers every question about its functions.** ``smarter.apps.backoffice.llmtool.toolkit.Toolkit`` is a
   structural protocol: the tools it offers, whether it ``owns`` a function, the function's display name and resource,
   who must agree to a call (``waits_for``), which resource's budget applies, the answer, and whether the answer may be
   cached. Each kind of tool has one toolkit, in the app that owns the resource. What only some toolkits need is a small
   protocol of its own beside it, e.g. ``NeedsToolRounds`` for one whose work takes more rounds of tool calls than
   ``SMARTER_MAX_TOOL_ROUNDS`` allows a prompt.
2. **A toolkit is loaded by a loader in its own app.** A loader is a function that takes the prompt's harness, as a
   ``ToolkitHost``, and returns the prompt's toolkit, or None. ``smarter.apps.backoffice.llmtool.toolkit_loaders``
   lists the loaders by dotted path, in the order in which their tools are offered. ``ToolkitHost`` names everything
   that a loader may use of the harness: the prompt, its messages and model, notes and errors for the chat, the
   guardrail screens and the system prompt's instructions.
3. **The harness keeps the prompt's toolkits by name, and nothing else.** It offers each toolkit's tools, records which
   toolkit offered each function, and asks a ``ToolCallDispatcher`` to answer every call. It holds no attribute for a
   kind of tool, and imports no toolkit's app.
4. **A function belongs to exactly one toolkit.** Offering a function that another toolkit of the prompt already
   offered raises ``SmarterConfigurationError``, so the order of the toolkits never decides which one answers.
5. **The LLM may call only what was offered.** A call of a function that no toolkit offered in this prompt is refused.
6. **Guard tests hold the rules**: every toolkit class implements the protocol, every listed loader exists and returns
   a toolkit, and no module of the harness imports a toolkit's app.

Alternatives Considered
-----------------------
- **An abstract base class for toolkits.** Rejected: the toolkits live in different apps with different bases, e.g.
  ``AccountMixin``, and a protocol asks only for the methods.
- **Loaders registered in each app's ``AppConfig.ready()``.** Rejected: the order of the tools would depend on the
  order of ``INSTALLED_APPS``. One list in llmtool makes the order explicit and testable.
- **Keep the first toolkit that owns a function.** Rejected: a name that two toolkits offer is a bug that should fail
  where it starts, not a precedence rule that nobody wrote down.

Consequences
------------
**Positive:**

- A new kind of tool is a toolkit and a loader in its app, plus one line in the list of loaders. No harness changes.
- Every harness, OpenAI's and Anthropic's, applies the same budgets, cache rules, confirmations and records.
- The harness's imports show what it depends on: the tool protocol, not the tools.

**Negative:**

- ``ToolkitHost`` grows when a loader needs something new of the harness, and every harness must provide it.
- The Interview's mixins still imported the Interview app, whose cart toolkit they hold while a cart step waits.
  :doc:`ADR-056 <056-harness-app>` moved them there.

Related ADRs
------------
- :doc:`ADR-033: Don't Repeat Yourself <033-dry>`, which the five chains broke
- :doc:`ADR-045: One Prompt Lifecycle, and a Thin Translation for Each Provider's API <045-harness-base-class>`,
  whose base this keeps free of tool policy
- :doc:`ADR-046: A Tool Call That Needs an Approver Stops the Prompt Until One Decides <046-tool-call-approvals>`,
  whose ``waits_for`` each toolkit answers
