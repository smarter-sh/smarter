"""
The machinery of a prompt: the harness, and what it shares with the rest of Smarter.

- :mod:`.harness`: :class:`~.harness.SmarterHarness`, which runs every prompt, and the api of each kind of Provider.
- :mod:`.thread`: the types and accessors of a session's message thread.
- :mod:`.prompt_cache`: the cache of the answers to a conversation's first message.
- :mod:`.budgets`: the budgets that a prompt must stay within.
- :mod:`.exception_map`: the HTTP status and message of each exception that a prompt may raise.
- :mod:`.internal_keys`: the names of the keys of the dictionaries that a prompt passes around internally, e.g. a
  request's ``messages`` and ``tools``, and of Smarter's own fields.
- :mod:`.protocols`: the signatures that a prompt's handler functions must have.
"""
