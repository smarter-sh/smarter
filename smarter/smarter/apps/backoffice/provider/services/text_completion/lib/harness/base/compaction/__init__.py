"""
Compaction: keep a long conversation within what the LLM reads at once, as a coding agent compacts its session.

Every request sends the whole conversation again, so each prompt of a long chat costs more than the one before, and a
long enough chat no longer fits in the model's context window. Before a request passes its threshold, the harness
compacts the conversation: it clears the results of old tool calls, which are usually its largest messages and the
least needed later; if that isn't enough, the LLM summarizes the older turns, and the requests send the summary in
their place, with the latest turns word for word. A later compaction updates the summary, so a chat can go on for as
long as the person wants, and still remember the order number from its first message.

The conversation's history never changes. A compaction adds a note to it, which says in words what Smarter did, and
which carries the compaction's record; each request reads the newest record and sends the conversation as it says.
The chat, the journal and the workbench keep every message.

The modules, in the order in which a compaction uses them:

- :mod:`.window`: how many tokens a request may send: the model's context window, learned or listed, less its
  answer, and the LLMClient's budget (``spec.config.compaction.maxContextTokens``, or
  ``SMARTER_LLM_MAX_CONTEXT_TOKENS``).
- :mod:`.budget`: how many tokens a request holds, from its characters and the ratio that the conversation's answers
  measured.
- :mod:`.planner`: what to clear, what to shorten and what to summarize, as a pure plan.
- :mod:`.transcript` and :mod:`.prompts`: the request that has the LLM write the summary.
- :mod:`.records`: the record that a compaction's note carries.
- :mod:`.view`: the conversation as a record says to send it, which
  :func:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.messages.provider_messages`
  applies to every request.
- :mod:`.mixin`: :class:`~.mixin.CompactionMixin`, which the harness runs before each request of a prompt, and after
  a model rejects one as too long.

See ADR-051, :doc:`/adr/051-compaction`.

This package's ``__init__`` imports none of its modules: :mod:`.view` is imported by the module that builds every
request, which the mixin imports in turn.
"""
