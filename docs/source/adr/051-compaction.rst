ADR-051: A Prompt Compacts Its Conversation, and Its History Keeps Every Message
================================================================================

Status
------
Accepted.

Context
-------
A model reads the whole conversation with every request. Smarter used to cut the oldest messages of a conversation
longer than 100,000 characters, whatever the model, so a long chat forgot its beginning, e.g. the person's name and
goal, while a model with a small window could still reject a request as too long, and the prompt failed. A large
tool result, such as a SQL query's rows, could fill most of a request on its own, long after anyone needed it.

Coding agents such as Claude Code face the same problem in long sessions, and solve it in layers: they clear old tool
results first, then have the model summarize the older part of the session, and keep the recent part word for word.
Smarter's conversations are also evidence (the journal, an instructor's review of a class), so whatever the
model reads, the conversation's record must keep everything that was said.

Decision
--------
1. **The thread is never rewritten.** A compaction adds a note to the conversation's thread, with its record
   (``CompactionRecord``): the summary, the model that wrote it, how many recent messages are sent word for word, the
   tool results that are cleared or shortened, the estimated tokens before and after, and the summary's tokens. Every
   request is built from the thread through one view (``compaction.view``), which applies the newest record. The chat
   shows the note; the history, the journal and the chat api keep every message.
2. **Compaction comes in layers, cheapest first** (``compaction.planner``). Before each request of a prompt's own
   Provider, the harness estimates the request's tokens. Past the LLMClient's ``threshold``, it clears old tool
   results, then shortens any result larger than a quarter of the budget, and only then has the LLM summarize the
   oldest turns, keeping at least ``keepRecentTurns`` turns, whole, never splitting a tool call from its result. The
   plan aims at 60% of the threshold, so that compactions are rare.
3. **The summary is the person's message, not the system's.** It is sent in a ``<conversation-summary>`` block that
   says it is a summary, so it carries no system-prompt authority: a person can't promote their own words to
   instructions by having them summarized. The system prompt is sent unchanged, never summarized.
4. **A later summary updates the previous one**, which the summarizer receives with the newly summarized messages, so
   nothing is summarized twice. A transcript longer than the summarizing model reads at once is summarized in chunks,
   each with the summary so far, and a chunk that the model rejects is cut in two.
5. **Limits come from the model and the LLMClient.** A request's limit is the smaller of the model's context window,
   less its answer, and the LLMClient's ``maxContextTokens`` (``SMARTER_LLM_MAX_CONTEXT_TOKENS`` by default). The
   window is the one that a rejection taught, then ``ProviderModel.context_window`` (from the provider's model
   catalog, or learned), then ``SMARTER_LLM_DEFAULT_CONTEXT_WINDOW``. Tokens are estimated from characters, at a
   ratio that each answer measures (the characters of its request against its ``prompt_tokens``), with no tokenizer.
6. **A rejection for length is recovered once or twice, never more.** A provider's message that the request exceeds
   the context window (``context_overflow``) teaches the window, if it names one, for the process and the model's row
   (a Celery task); the harness compacts the conversation and sends the request again, at most twice in a prompt. Only
   the request built from the conversation is: an Interview's or a side-by-side variant's has messages of its own.
7. **A failed summary never fails the prompt.** The request is sent, cut to its limit by its oldest turns, as before,
   ``llm_context_compaction_failed`` reports it, and the prompt doesn't try again until its next message.
8. **The summary is billed and journaled like any model call**: a ``compaction`` charge to the LLMClient and its
   Provider, and a journal entry with the model and the counts, never the conversation's text.

Alternatives Considered
-----------------------
- **Rewrite the thread with the summary.** Rejected: the record would lose what the person said, which is the
  journal's whole point, and a bad summary could not be undone.
- **Count tokens with each provider's tokenizer.** Rejected: there is none for most providers, and a request's own
  ``prompt_tokens`` calibrates the estimate for every model at no cost.
- **Send the summary as a system message.** Rejected: whatever the person wrote would then carry the authority of
  the LLMClient's system prompt.
- **A fixed cap of characters, per model.** Rejected: it either wastes a large window or overflows a small one, and
  forgets the beginning either way.
- **A separate summarization service, or a Celery task.** Rejected: the request that needs the summary waits for it
  anyway, and the prompt's Provider, credentials and quirks are already at hand.

Consequences
------------
**Positive:**

- Long chats keep what matters from their beginning, and cost about the same per turn however long they grow.
- A model with a small window works without per-model settings; one rejection teaches it.
- Every harness, OpenAI's and Anthropic's, compacts the same way, because the base harness does it.

**Negative:**

- A summary costs a model call, about once per compaction, charged to the LLMClient.
- A summary can lose a detail. ``keepRecentTurns``, the summarizer's instructions, and an LLMClient's own
  ``instructions`` limit this, and the history keeps the original.
- Token estimates are approximate until the first answer measures the ratio; the threshold leaves room for the error.
