ADR-045: One Prompt Lifecycle, and a Thin Translation for Each Provider's API
==============================================================================

Status
------
Accepted. Issue #1325.

Context
-------
A harness is the code that runs one prompt: it takes a person's message to the LLM and brings back the answer.
Smarter has one, ``SmarterHarness``, for every Provider. Most of it is Smarter's own rules, which don't
depend on any provider: guardrails, budgets and charges, the answer cache, toolkits and tool calls, confirmations,
content choices, side-by-side tests, Interviews and memory. They are written as mixins of the OpenAI harness, under
``lib/harness/openai/``, beside the few modules that actually speak OpenAI's api. The base class,
``SmarterHarnessBase`` in ``lib/harness/base/``, holds the state, settings, validation, the introduction, notes and
charges, but not the lifecycle. So a harness for an api that isn't OpenAI-compatible, such as Anthropic's Messages
api, would have to copy the rules or inherit from a class built around OpenAI.

A review of the modules shows what the coupling is. The neutral modules never import OpenAI's client or call it.
They use OpenAI's *types* as data: thread messages, tool calls, the completion and its usage. Those types are also
Smarter's stored format: the conversation's messages, the journal, the answer cache, the chat api's contract, and
the request body that ADR-044 promises can be rebuilt. Interview generation also sends the provider requests of its
own, so the lifecycle needs to send more than one request per prompt, and a side-by-side test sends one of them to
a second Provider, which may speak another api.

Three components outside the harness call ``openai.chat.completions.create()`` directly: provider verification
(``provider/verification/provider_model.py``), the guardrails' LLM strategies
(``guardrail/services/strategies/clients.py``) and the visitor dossier analyst (``visitor/dossiers/analyst.py``).
Nothing on a Provider says which api it speaks.

Decision
--------
1. **One harness runs every prompt's lifecycle, for every provider.** ``SmarterHarness``, in the package
   ``lib/harness/``, holds only ``harness()``, which runs the steps of a prompt in order. Each step is a mixin in
   ``lib/harness/lifecycle/``. Every module of ``lib/harness/openai/`` that holds a rule moves to
   ``lib/harness/base/``: caching, confirmations, content choices, guardrails, the Interview, side by side, tool
   calls, toolkits and model warnings.
2. **OpenAI's Chat Completions types are Smarter's conversation format.** Inside Smarter, a thread message is a
   ``ChatCompletionMessageParam``, a tool call is a ``ChatCompletionMessageToolCall``, a tool is an OpenAI function
   tool, and an answer is a ``ChatCompletion`` with its ``CompletionUsage``, built and read with
   ``smarter.lib.openai.messages`` and ``lib/thread.py`` as today. ``lib/harness/base/`` may import ``openai.types``,
   and nothing else from the ``openai`` package. A guard test holds it.
3. **A provider api translates, and does nothing else.** ``ProviderApi``, an ``abc.ABC`` in
   ``lib/harness/base/``, is built for one Provider, and declares four abstract methods:

   - ``complete(request)``: translate a Chat Completions request into the provider's api, send it, and translate the
     answer into a ``ChatCompletion``;
   - ``request_body(request)``: the JSON body that ``complete()`` sends, for rule 6;
   - ``rejection_of(error)``: translate the provider's error into Smarter's description of it (its HTTP status and
     message, and what it rejected: a parameter, a reasoning effort, or tools at that effort), or None for an
     error that isn't the provider's, so that the base's retries, e.g. without tools, stay neutral;
   - ``auth_headers()``: the headers that authenticate a request that Smarter sends without the api's SDK, e.g. the
     connectivity check of a Provider's verification.

   ``lib/harness/openai/`` keeps only its ``ProviderApi``, from today's ``completions.py`` and the OpenAI error
   parsing. ``lib/harness/anthropic/`` implements one with the ``anthropic`` package's own types (ADR-031, rule 4).
   The harness holds the api of its Provider, and a side-by-side variant uses the api of its own.
4. **A Provider says which api it speaks.** ``Provider`` gains an ``api`` field, whose choices are
   ``openai-chat-completions`` (the default, so every existing Provider is unchanged) and ``anthropic-messages``,
   with a field in the Provider manifest. ``provider_api_for(provider)`` picks the ``ProviderApi`` class by it,
   from one registry.
5. **Everything that sends a provider a completion goes through its** ``ProviderApi``: the lifecycle, Interview
   generation, side-by-side variants, provider verification, the guardrails' LLM strategies and the dossier
   analyst. Then each of them works with every api, and none keeps a second copy of the translation.
6. **ADR-044 holds for each api.** The body that Smarter can rebuild at any point is the body for the Provider's own
   api: Chat Completions for an OpenAI-compatible Provider, Messages for an Anthropic one. ``curl`` sends it to that
   provider, with its url and api key added.

Alternatives Considered
-----------------------
- **A provider-neutral message model of Smarter's own.** Every harness, OpenAI's included, would translate at its
  edges, and the stored conversation, the journal, the answer cache and the chat contract would change format, with
  a migration of the stored data. It would also mean writing and maintaining types that OpenAI already maintains
  (ADR-031, rule 4). The gain is that no provider's format is privileged, but nearly every provider already offers
  the Chat Completions format, so it is the closest thing to a common one.
- **Reach Anthropic through its OpenAI-compatible endpoint.** It needs no new harness, but it covers only part of
  Anthropic's api, and it leaves the lifecycle locked inside the OpenAI harness for the next api that has no such
  endpoint.
- **A full harness for each api,** each with its own copy of the rules. The rules would drift apart, as the third
  copy of any code does (ADR-033).
- **The translation as abstract methods of an abstract harness,** with a subclass for each api. A side-by-side
  variant needs the translation of a second Provider within one prompt, and verification, the guardrails and the
  dossier analyst need it with no prompt at all, so none of them could reach it without building a harness of the
  right class.
- **Infer the api from the Provider's base url.** It needs no field, but a url can't say whether
  ``api.anthropic.com`` is meant through its native api or its OpenAI-compatible one.

Consequences
------------
**Positive:**

- A new api is its translation alone, a ``ProviderApi`` about the size of today's ``completions.py``.
- Smarter's rules have one implementation, so a guardrail, a budget or an Interview behaves the same with every
  provider.
- Stored conversations, journal records, answer-cache keys and the chat contract don't change.

**Negative:**

- What a provider can express beyond the Chat Completions format, e.g. Anthropic's thinking blocks and citations,
  is lost in translation, or needs Smarter's own fields on the thread (``smarter_*``, as for its notes).
- ``Provider.api`` is a schema change: a migration, a manifest field, and a change to the api contract and the SDKs'
  models.
- Moving verification, the guardrails' strategies and the dossier analyst onto ``complete()`` touches three apps.
- ``complete()`` takes whole requests, so a Provider of another api can't have its models' streaming checked:
  verification leaves that check inconclusive. The checks of OpenAI's own endpoints, e.g. image generation, audio
  and fine-tuning, apply to OpenAI's api alone, as do the guardrails' embeddings and moderations.
- OpenAI's JSON mode has no counterpart in Anthropic's api, whose structured outputs need a schema. The Messages api
  relies on the request's instructions, which JSON mode requires anyway, and unwraps a JSON answer from a code fence.

Related ADRs
------------
- :doc:`ADR-031: Pydantic Models Over Raw JSON <031-pydantic-over-json>`, whose rule 4 gives each api its vendor's types
- :doc:`ADR-033: Don't Repeat Yourself <033-dry>`, behind rules 1, 3 and 5
- :doc:`ADR-044: Every LLM Request Can Be Rebuilt as a Standalone JSON Body <044-reproducible-provider-requests>`,
  which rule 6 extends to each api
