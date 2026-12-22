ADR-044: Every LLM Request Can Be Rebuilt as a Standalone JSON Body
=====================================================================

Status
------
Accepted. ``RequestResponseMixin.provider_request()`` in
``smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.request_response`` builds
the body, from the messages that ``provider_messages()`` in the same package prepares for every request Smarter sends.

Context
-------
In each turn of a conversation, Smarter sends the LLM provider one JSON request: the model, the messages, the
temperature, the token limit, the tools and the tool choice. That request is the most useful record of the turn,
because it is exactly what the LLM read. A prompt engineer sends it with ``curl`` to an OpenAI-compatible
``v1/chat/completions`` api, or pastes it into the Prompt Passthrough page, to reproduce an answer outside Smarter and
change one thing at a time. An operator who investigates an answer, years later, needs to show what the LLM was given.

Smarter doesn't store that request as it is sent, and it shouldn't. Each turn's request repeats every message of
the conversation, so storing each one whole grows with the square of the conversation's length. The way Smarter
stores a conversation has changed several times for that reason: one row per turn with the whole thread, then
hashed blobs shared between journal entries, then one row per message. Each change was made for storage and speed,
and each could have lost the ability to rebuild the request without anybody noticing, because nothing named it as a
requirement.

Decision
--------
1. **At any point in a conversation, Smarter can build the exact request body that it sends the LLM provider.** The
   body is a standalone JSON object: ``curl`` can POST it to an OpenAI-compatible ``v1/chat/completions`` api, with
   only the provider's url and api key added, and the provider accepts it.
2. **One code path builds it.** The request that Smarter sends and the copy that a person downloads come from the
   same functions, so that they can't differ. No other component, e.g. Smarter Chat, rebuilds it from its own copy
   of the conversation.
3. **The body holds nothing of Smarter's own**: no ``smarter`` or ``smarter_error`` messages, no ``smarter_*``
   fields, no references to stored rows or hashes that need Smarter to resolve, and no api url or key.
4. **Storage and journaling may change; this guarantee may not.** Any change to how a conversation is stored,
   cached or journaled must keep rule 1 true, for the conversation's whole life on the platform and for each turn
   that the journal keeps. A design that can't rebuild the body is rejected, however much it saves.
5. **Tests hold it.** A test builds the body for a conversation of several turns with a tool call, and checks that
   the ``openai`` package's request types accept it and that it holds nothing of Smarter's own.

Alternatives Considered
-----------------------
- **Store every turn's request whole.** It satisfies rule 1 trivially, but its storage grows with the square of the
  conversation's length, which is the problem that every storage change was made to solve.
- **Let each client rebuild the body** from the conversation it displays. Smarter Chat holds the thread, but the
  rules that turn it into a request (leaving out Smarter's notes, the Markdown instructions in the system prompt,
  trimming the oldest turns, pairing each tool reply with its call) live in the backend. A second copy of them, in
  TypeScript, would drift from the first.
- **Rebuild it only when somebody asks**, from whatever is stored then. Without a rule, the next storage change
  could make that impossible, as each earlier one nearly did.

Consequences
------------
**Positive:**

- Any answer can be reproduced outside Smarter, with standard tools.
- Storage can keep changing for speed and size, with a fixed test of whether a change is acceptable.
- The request that a person downloads is the request that Smarter sends.

**Negative:**

- Every storage and journaling design must answer how it rebuilds the body, which constrains it, e.g. a journal that
  leaves out the conversation's messages must still be able to rebuild each turn's request from what it does keep.
- The workbench receives the whole conversation with each response, so that its download is current.

Related ADRs
------------
- :doc:`ADR-031: Pydantic Models Over Raw JSON <031-pydantic-over-json>`, whose model of the body,
  ``PromptChatApiProviderRequest``, the workbench receives
- :doc:`ADR-033: Don't Repeat Yourself <033-dry>`, behind rule 2
