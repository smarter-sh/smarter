ADR-048: An LLMClient Asks Another as a Tool, In-Process, Within Limits on Depth and Loops
==========================================================================================

Status
------
Accepted.

Context
-------
No single assistant knows everything that an organization knows. The registrar's assistant knows which courses have
seats left, and the bursar's knows what a student owes, each from its department's own records and with its
department's rights (:doc:`ADR-036 <036-account-hierarchy>`). An enrollment assistant that could ask them, during a
chat, would answer what a visitor actually wants to know.

An Orchestrator (:doc:`ADR-037 <037-orchestration-runtime>`) already combines LLMClients, but its runs are started
through the api and go on in the background, so no LLM can start one in the middle of a chat. An LLM that may ask
other LLMs also brings three risks of its own: a question that goes round in a circle, a chain of questions deeper
than anybody meant, and a cost that grows with every step.

Decision
--------
1. **The LLMClients that an LLMClient may ask are listed in its manifest.** ``spec.config.agents.llmClients`` names
   them, by name in the owner's account tree, or by name in another account with ``accountNumber``, which the owner
   must be able to read, as an Orchestrator's harnesses are found. They are linked by a join table,
   ``LLMClientAgent``, with foreign keys, so an LLMClient that another one asks can't be deleted until the other no
   longer lists it, and a clone asks the same ones.
2. **Each is a built-in tool**, ``smarter_agent_<name>``, whose only argument is the question. The asked LLMClient
   reads only that question: not the conversation, nor anything that Smarter knows about the visitor.
3. **The question is asked in-process, as an Orchestrator's step is.** Smarter prompts the asked LLMClient with
   ``send_message()``, as its owner, so its tools, guardrails, budgets and journal apply unchanged, and it is charged
   for its answer, which its budget must allow. The answer is a tool result, which the asking LLMClient's tool
   guardrails screen, and the prompt that received it is never cached.
4. **The chain of LLMClients is a context variable.** Every prompt adds its LLMClient to it, in
   ``prompt_context()``, for the length of the prompt, so a prompt that another started sees the chain that leads
   to it. An LLMClient already in the chain is never offered, so no question goes round in a circle. The platform's
   operator caps the chain's depth, in ``SMARTER_AGENT_MAX_DEPTH`` (2 by default, 0 to turn the feature off),
   because no manifest's author sees the whole chain.
5. **The questions of one conversation are capped.** ``maxPerConversation`` (3 by default, at most 20) counts the
   answered questions in the conversation's thread, so no table keeps count.
6. **An asked LLMClient never waits for a person.** Nobody is in its chat, and the visitor is waiting for its answer,
   so a call of its own that needs a person's agreement is declined, and its LLM is told why, and its Interview is
   skipped. The asking LLMClient may
   still require an approver for the question, by naming the asked LLMClient in ``spec.config.approval.tools``.
7. **The two conversations name each other.** The asked LLMClient keeps one session for each asking conversation, so
   it remembers that conversation's earlier questions. The session's url names the asking session, and the asking
   session's record of the tool call names the asked session.

Alternatives Considered
-----------------------
- **Start an Orchestrator run from a chat.** Rejected: a run is asynchronous, and a visitor waits for an answer.
- **Hand the asked LLMClient the whole conversation.** Rejected: it would carry the visitor's words and Smarter's
  knowledge of them into another account, which then decides nothing about what it receives.
- **A JSON field of names, as for actions.** Rejected: a deleted or renamed LLMClient would make its tool silently
  disappear, where a foreign key keeps it from being deleted and shows its rename.
- **A depth chosen by each manifest.** Rejected for the reason in decision 4.
- **Queue the question to a worker.** Rejected: the chat waits for the answer either way, and in-process keeps the
  chain in one context.

Consequences
------------
**Positive:**

- An organization's assistants can work together during a chat, with no code, without loosening any account's
  sharing, and each department pays for its own answers.
- A question can't loop, and can't go deeper than the operator allows.

**Negative:**

- No single budget caps a chain's cost: each LLMClient pays for its own answer, as in ADR-037.
- Each question adds an LLM's answer to the chat's wait, so a chain of two can make a reply noticeably slower.
- The asked LLMClient's own progress isn't shown in the chat: the visitor sees only that it was asked.

Related ADRs
------------
- :doc:`ADR-036: Account Hierarchy and Resource Sharing <036-account-hierarchy>`, whose sharing decides which
  LLMClients another may ask
- :doc:`ADR-037: Orchestration Runtime <037-orchestration-runtime>`, whose steps prompt LLMClients the same way
- :doc:`ADR-046: A Tool Call That Needs an Approver Stops the Prompt Until One Decides <046-tool-call-approvals>`,
  which an LLMClient may apply to its questions
- :doc:`ADR-047: The Manifest Chooses Where an Action Goes, and the LLM Only What It Says <047-actions>`, the other
  built-in tools that a manifest sets up
