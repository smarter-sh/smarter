"""
What describes a conversation with an LLM, for the harness and the rest of Smarter.

- :mod:`.thread`: the types and accessors of a session's message thread.
- :mod:`.internal_keys`: the names of the keys of the dictionaries that a prompt passes around internally, e.g. a
  request's ``messages`` and ``tools``, and of Smarter's own fields.
- :mod:`.exception_map`: the HTTP status and message of each exception that a provider's api may raise.
"""
