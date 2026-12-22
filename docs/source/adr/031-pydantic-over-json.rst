ADR-031: Pydantic Models Over Raw JSON
======================================

Status
------
Accepted

Context
-------
Much of what Smarter's code builds, returns and reads is JSON: api responses, the configuration of a
chat, an LLM's completion, the rows of a chat session's history. Much of it used to be handled as raw
JSON: nested ``dict`` objects built key by key, renamed by searching for strings in their keys, read
with chains of ``.get()``, and typed, if at all, as ``list[Any]`` or ``dict[str, Any]``.

Raw JSON carries whatever is put into it, and nothing checks what comes out. A review of the Smarter
Chat apis found three disclosures that had gone unnoticed for that reason:

- The configuration that a deployed LLMClient returns to any page that embeds it included its
  owner's profile, because the LLMClient was serialized with every field (``fields = "__all__"``).
- A prompt's result included the complete requests to and responses from the LLM, system prompt and
  tool results included.
- The completion's ``metadata`` described each tool call's plugin with its owner's profile.

The same looseness hid drift between the backend and its clients: the React app's test fixtures,
written by hand, had diverged from what the backend actually returned, and its tests passed anyway.
Raw JSON also leaves type checkers blind. A Django REST Framework serializer's ``.data`` is a
``ReturnDict``, even when it holds a list.

The same habit spread to the protocols of the LLM providers that Smarter calls. Code built OpenAI chat
messages as dict literals (``{"role": "user", "content": text}``), read them with string keys or with
constants that merely named the keys, and kept hand-written copies of the completion's shape. A
protocol that Smarter doesn't own changes on its vendor's schedule: a field is renamed, a role is
deprecated, a content part gains a new type. Hand-written JSON doesn't notice. It keeps sending the old
shape until a provider rejects it, and the fix means finding every literal in the codebase by hand.

Smarter already validates its manifests with Pydantic (:doc:`ADR-005 <005-manifests>`), and that
approach has proved reliable.

Decision
--------
Any sizable JSON that code builds, returns or reads is modeled with Pydantic.

1. **Build the data from the model**, then dump it (``model.model_dump(mode="json")``). Don't build a
   dict and validate it afterwards, and don't merely document its shape.
2. **No** ``list[Any]`` **or** ``dict[str, Any]``. A list holds a named model. A value that is truly
   arbitrary JSON, such as a tool's result, is ``pydantic.JsonValue``, which is exactly JSON, unlike
   ``Any``.
3. **Serialized Django ORM rows are models of the row.** The model has exactly the row's fields, and
   forbids any other (``extra="forbid"``). A ``from_model(row)`` classmethod builds it from the
   instance, not from a serializer's output. A foreign key is the related row's id. A field with
   ``choices`` is a ``Literal``, and a test fails if the two differ.
4. **A vendor's protocol uses the vendor's own types.** When a provider publishes an SDK with types
   for its protocol, Smarter's code builds, passes and reads the protocol through those types, never
   through dict literals, string keys or its own copies of the shapes. For the OpenAI chat protocol,
   which every LLM provider that Smarter calls speaks, that is the ``openai`` package:

   - What is sent is its ``...Param`` TypedDicts (``ChatCompletionMessageParam`` and its per-role
     members, content parts, ``ChatCompletionFunctionToolParam``, ``CompletionCreateParamsNonStreaming``),
     and what comes back is its Pydantic models (``ChatCompletion``, ``Choice``,
     ``ChatCompletionMessage``).
   - A message's keys and roles, the OpenAI protocol's and Smarter's additions to it together, are
     named everywhere by one class, :class:`smarter.lib.openai.enum.OpenAIMessageKeys`, and never
     spelled as strings anywhere else, in code or tests. Its OpenAI roles are read from the ``openai``
     package's own types (each message TypedDict's ``role`` ``Literal``, and ``ChatCompletionRole``),
     so a role that the package renames or drops fails on import. Its keys are the TypedDicts' field
     names, which the package holds in no value; type checkers accept ``message[key]`` only for a
     ``Final`` string they can read, so each key is spelled once, in that class, and checked on import
     against its openai type. Smarter's own roles (``smarter``, ``smarter_error``) are read the same
     way, from the message types of :mod:`smarter_types.messages`, and its own key
     (``smarter_is_new``) is defined beside them. No other module declares a role, a set of roles,
     or a ``Literal`` of them.
   - Every openai message is built, and its text read, with the helpers in
     :mod:`smarter.lib.openai.messages` (``user_message()``, ``tool_message()``, ``reply()``,
     ``content_text()``, ...), never by calling a ``...Param`` TypedDict with a role: the roles are
     read at runtime, so only a builder, which knows the message's type, can tell the type checker
     which role it is. A conversation's thread, which also holds Smarter's own messages, is
     typed ``SmarterThreadMessage`` and read through the accessors in
     :mod:`smarter.apps.backoffice.provider.services.text_completion.lib.thread` (``role_of()``,
     ``content_of()``, ``with_content()``, ...).
   - Where Smarter extends the protocol (its ``smarter`` and ``smarter_error`` messages, a tool
     message's ``name``), the extension is a TypedDict that builds on the vendor's, in one module,
     :mod:`smarter_types.messages`. The platform and the Smarter Python SDK both import it from the
     ``smarter-types`` package, and the platform re-exports it from its thread module.
   - Data that arrives as raw JSON, such as a client's request, is validated into these types where it
     enters (``ChatCompletion.model_validate()``), and data that is stored as JSON, such as a journal
     record, leaves them through one function (``messages_json()``), not through hand-built dicts.
   - Tests build their fixtures with the same types and helpers. A test that feeds deliberately
     invalid input, to check that it is refused, is the one place for a raw dict, and says so in a
     comment.

   When the vendor changes or deprecates a field, the type checkers flag every use of it, and
   upgrading the SDK is how Smarter finds out. A shape for which no vendor type exists is modeled with
   Pydantic, as rule 1 says, with the fields that the code reads; it allows extra fields only where
   providers add their own, and its docstring says so.
5. **Transformations are methods** of the model, such as a public view of a configuration, or its
   form in an older version of an api, rather than functions that rewrite dumped dicts.
6. **JSON that leaves the repository gets a published schema.** When a client in another language
   reads the data, for example a React app or an npm package, the repository commits the models' JSON
   Schema (``pydantic.json_schema.models_json_schema``), the client generates its types from it, and
   a test fails when the committed schema is out of date.
7. **A tightened type is checked against real data**, the rows of a real database and a real
   response, not only the test fixtures.

The Smarter Chat api contract, :mod:`smarter.apps.backoffice.prompt.contract`, is the reference implementation:
its models build the responses, its strict models of ORM rows build the configuration's lists, its
schema is ``chat-contract.schema.json``, and Smarter Chat generates its TypeScript types from it
(``make chat-contract``).

Alternatives Considered
-----------------------
- **Django REST Framework serializers.** They suit model CRUD apis, but their output is untyped
  (``ReturnDict``), and ``fields = "__all__"`` exposes whatever a model gains later. They also can't
  describe data that isn't a model, such as an LLM's completion.
- **TypedDict, for Smarter's own data.** It gives type checkers the shape, but validates nothing at
  runtime, and can't produce a JSON Schema for clients. A vendor's TypedDicts are the exception of
  rule 4: the vendor owns and maintains them, and its SDK validates what it sends.
- **Smarter's own copies of a vendor's shapes.** A copy looks typed but checks nothing: it drifts
  from the protocol silently, and a deprecation in the SDK never reaches it.
- **String literals for a message's keys and roles, checked only by the vendor's TypedDicts.** The
  type checker verifies a literal only where it meets a TypedDict, not in a comparison, a set, a test
  fixture or a dict built for validation, and Smarter's own roles have no vendor type at all. Spelled
  across hundreds of call sites, the literals became one-off strings that nothing tied together, so
  ``OpenAIMessageKeys`` names them all, and reads from the vendor's types whatever they hold as values.
- **Dataclasses.** Like TypedDict, without validation or schema generation, and with no support for
  extra fields where they're needed.
- **Documenting the shapes.** The documentation drifts from the code, and nothing enforces it.

Consequences
------------
- **Positive:**

  - Data that leaves the platform contains exactly what its model declares: a field that isn't
    declared, such as an owner's profile, is rejected or left out, not carried along.
  - Type checkers and IDEs see real types, and invalid data fails where it is built, not in a client.
  - Clients in other languages generate their types from the same models, and tests catch drift on
    both sides.
  - The models document the data, in docstrings that Sphinx publishes.
  - A change to a vendor's protocol shows up as type errors when its SDK is upgraded, in every place
    that uses the changed part, rather than as requests that fail in production.

- **Negative:**

  - Every change to the data's shape is also a change to its model, and, for published data, to its
    schema and its clients' generated types.
  - A strict model fails on data it doesn't expect, such as legacy rows, so a tightened type must be
    validated against real data before it ships.
  - Models of ORM rows duplicate the rows' fields, so a model's tests must check the parts that can
    drift, such as ``choices``.
  - A vendor's TypedDicts are unions with optional keys, so reading them takes an accessor or a
    narrowing step, and a list of them often needs an explicit annotation, where a dict would have
    been read with a plain key.

Related ADRs
------------
- :doc:`ADR-005: Manifests <005-manifests>`
- :doc:`ADR-006: REST API <006-rest-api>`
- :doc:`ADR-023: API Versioning <023-api-versioning>`
