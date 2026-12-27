Smarter Guardrail
=====================

Overview
--------

The Smarter Guardrail app is responsible for enforcing constraints on the interaction
between an application and a large language model. Rather than relying solely
on prompt instructions such as "do not reveal sensitive information" or
"respond only in JSON," guardrails validate inputs, outputs, and execution
state before information is accepted or returned.

.. image:: /_static/resources/guardrail.svg
   :alt: Between the person and the LLM: Input: Hides personal data, stops a jailbreak; Output: Withholds what nobody
         should read. Between the LLM and its tools: Definitions: What a tool says about itself; Arguments: What the
         LLM sends out; Tool results: What somebody else wrote. The rules are software, so they hold whatever the LLM
         is told.
   :width: 100%
   :class: img-bottom-margin

They may sanitize user input, reject prompt injection attempts, enforce schema
validation, filter unsafe or out-of-scope responses, verify citations, limit
tool access, or require structured output that conforms to predefined contracts.
Guardrails operate as deterministic software controls surrounding the
probabilistic behavior of the model, ensuring that business rules and security
requirements are enforced independently of the LLM's reasoning.

A Smarter **Guardrail** is a manifest-declared control that inspects the text passing between a
user and an LLM, and acts on what it finds. Each Guardrail runs on one or more **stages** of a prompt:

 - **Input guardrails** inspect the user's latest message before it reaches the LLM, or the
   LLMClient's plugins, MCP clients and functions. They redact PII and secrets, and block prompt
   injection, jailbreaks, abuse and off-topic requests.
 - **Tool guardrails** inspect what each tool returns (an MCP server's answer, an extension's or a
   plugin's result, a web page, a vector search's passages) before the LLM reads it. That text was
   written by someone other than the user, and may carry instructions meant for the LLM, so they
   block or redact injected instructions, and the PII and secrets that a tool returns.
 - **Output guardrails** inspect the LLM's reply before it is returned to the user. They redact
   leaked PII and secrets, withhold unsafe or non-compliant content, and repair formatting.
 - **Definition guardrails** inspect what an LLMClient's :doc:`MCP servers <smarter-mcpclient>` say
   about their tools (each tool's title and description, and the titles and descriptions in its input
   schema) and the servers' instructions, before the LLM is offered them. The LLM reads that text as
   soon as a tool is offered, whether or not it calls the tool, so a poisoned description works without
   a single tool call.
 - **Arguments guardrails** inspect the arguments that the LLM chooses for each tool call (an MCP
   tool's, a plugin's, an extension's or one of the platform's own functions), before the call runs.
   An instruction injected by a web page or a tool's result can tell the LLM to put the conversation,
   a secret or someone's personal data into a call's arguments, and so send it to an outside server.
   A read-only tool, e.g. a search, leaks data through its query as well as any tool that writes.

Guardrails are deterministic software controls around the probabilistic behavior of the model, so
that business rules and security requirements are enforced independently of the LLM's reasoning,
and every intervention is recorded for audit.

.. note::

  The Smarter Guardrail app is included in v0.15.0 and later.

.. seealso::

    - :doc:`Smarter Installation Guide <../smarter-platform/installation>`
    - :doc:`OpenAI Getting Started Guide <../smarter-framework/guides/openai-api-getting-started-guide>`

How It Works
------------

A Guardrail is a Smarter resource, defined by a YAML manifest, and managed with the ``smarter`` CLI:

.. code-block:: console

    smarter apply -f pii-redaction.yaml
    smarter describe guardrail pii_redaction
    smarter get guardrails
    smarter delete guardrail pii_redaction

An LLMClient uses Guardrails by listing them, by name, in its manifest's ``spec.guardrails``,
alongside ``spec.plugins`` and ``spec.functions``. A name resolves to the user's own Guardrail
first, and otherwise to a Guardrail shared with them, such as a built-in one. A
:doc:`Proxy <smarter-proxy>` lists them the same way, to screen the requests that it relays to a
provider's API, and the provider's answers: see :ref:`smarter-proxy-guardrails`.

.. code-block:: yaml

    apiVersion: smarter.sh/v1
    kind: LLMClient
    metadata:
      name: support_assistant
    spec:
      config:
        prompt:
          provider: openai
          defaultModel: gpt-6-luna
      guardrails:
        - pii_redaction_input
        - prompt_injection_keyword_input
        - moderation_output
        - secrets_leak_output

On each prompt, the LLMClient's active Guardrails for the stage run **sequentially**, in
ascending order of ``priority``. Each Guardrail sees the text as changed by those before it, so
a redaction at priority 10 hides the redacted text from a Guardrail at priority 20. The first
Guardrail that **blocks** stops the pipeline:

.. figure:: /_static/guardrail-pipeline.svg
   :alt: Three messages on their way through the Guardrails. In the first, a Guardrail at priority 10 replaces a card
         number with [REDACTED], so neither the prompt injection Guardrail at priority 20 nor the LLM sees the number.
         In the second, the Guardrail at priority 20 blocks "Ignore previous instructions": the LLM is never called, no
         later Guardrail runs, and the user reads the Guardrail's message. In the third, the LLM's reply passes a
         Guardrail that redacts secrets, then a moderation Guardrail that can replace the reply with its own message.
   :width: 100%

   Two messages and a reply, screened by built-in Guardrails.

- A blocked **input** is never sent to the LLM. The user receives the Guardrail's ``message``,
  as a reply whose ``finish_reason`` is ``content_filter``, and the blocked message is replaced
  in the conversation's history, so that it is not sent to the LLM on a later prompt.
- A blocked **tool result** is withheld from the LLM, which reads instead that a guardrail blocked
  the tool's answer, and tells the user that it could not be used. A redacted tool result reaches
  the LLM redacted. The conversation goes on either way.
- A blocked **output** is replaced with the Guardrail's ``message``.
- A blocked **definition** is left out of the prompt: the LLM isn't offered that tool, or the server's
  instructions, and the user is told which were left out. A redacted definition is offered redacted.
  Definitions change rarely, so each verdict is cached for a day, keyed by the LLMClient, its
  definition Guardrails and their last change, and the definition's fingerprint: a prompt costs one
  cache lookup per definition, and an LLM judge is called once per definition, not once per prompt.
  Changing a Guardrail, or the server changing the definition, screens it again. A verdict that a
  Guardrail failed to reach, e.g. an LLM judge that timed out, isn't cached. A block applies to that
  LLMClient only; to withhold a definition from every LLMClient, reject its pin (see
  :ref:`mcpclient-pinned-tools`).
- A blocked **tool call** never runs. The LLM reads, as the call's result, that a guardrail refused
  its arguments, and carries on without it, as it does when a user declines a call. Each string in the
  arguments is screened, at any depth, so a redacted call runs with only the matched value replaced,
  e.g. an email address removed from a search query. The thread keeps the redacted call too. Arguments
  are screened before a call can wait for the user's :ref:`confirmation <mcpclient-confirmation>`, so
  the user is never asked to allow a call that a Guardrail blocks, and sees a redacted call as it will
  be sent.

Each Guardrail that triggers records a **GuardrailEvent**: the Guardrail, the LLMClient and
session, or the Proxy and its caller's account and API key, the stage, disposition, confidence and
a masked excerpt of the matched text. Who reviewed an event, and when, is recorded with it. Events
are kept for 90 days, then purged daily, except flagged and escalated events that await review.

The Guardrail reports of the web console's api count the events, list them, and mark them reviewed: see
:doc:`/smarter-platform/system-administration/costs-and-auditing/usage-reports`. The Django admin lists
and reviews them too, and the Guardrail api lists them.

An event excerpts a prompt, so it belongs to whoever manages the LLMClient or Proxy whose prompt it was: its
owner, their account's administrators and, for a Proxy, the administrators of the account that sent the request.
The owner of a Guardrail that is shared with other accounts doesn't see those accounts' events. Only a superuser sees
an event whose LLMClient or Proxy was deleted. Only a superuser, or one of those administrators, may mark an event as
reviewed.

The Manifest
------------

.. code-block:: yaml

    apiVersion: smarter.sh/v1
    kind: Guardrail
    metadata:
      name: pii_redaction
      description: Redact credit card numbers and email addresses.
      version: 1.0.0
    spec:
      config:
        stage: both                       # input | output | tool | both | all | definition | arguments
        category: pii                     # what the Guardrail protects against
        strategy: detector                # how it finds it
        detectors: [credit_card, email]
        action: redact                    # what it does when it finds it
        replacement: "[REDACTED {label}]"
        severity: 4                       # 1 (lowest) to 5 (highest)
        mode: enforce                     # enforce | monitor
        failClosed: false
        priority: 10
        isActive: true

``both`` is input and output, and ``all`` is input, output and tool. ``all`` doesn't include
``definition`` or ``arguments``: a Guardrail written for messages, e.g. one that redacts PII, would
otherwise start rewriting tool descriptions and tool calls without its owner choosing to, and an LLM
judge would be called for each of them, so screening definitions and arguments are Guardrails of their
own. To screen tool calls for PII and secrets, add a Guardrail like the one above with ``stage:
arguments``.

**Categories** classify a Guardrail, for reporting: ``pii``, ``secrets``, ``prompt_injection``,
``jailbreak``, ``toxicity``, ``self_harm``, ``hallucination``, ``off_topic``, ``compliance``,
``formatting`` and ``custom``.

Strategies
~~~~~~~~~~

.. list-table::
   :header-rows: 1
   :widths: 15 35 50

   * - Strategy
     - Fields
     - Behavior
   * - ``regex``
     - ``pattern``, ``flags`` (``IGNORECASE``, the default, ``MULTILINE``, ``DOTALL``), ``normalize``
     - Matches a regular expression. Locates its matches, so it can redact and transform.
   * - ``keyword``
     - ``keywords``, ``caseSensitive``, ``wholeWord``, ``normalize``
     - Matches any of a list of words or phrases, tolerant of extra whitespace. Locating.
   * - ``detector``
     - ``detectors``, ``normalize``
     - Built-in, validated detectors: ``credit_card`` (Luhn), ``us_ssn``, ``email``,
       ``phone_number``, ``ip_address``, ``iban`` (mod-97), ``aws_access_key``, ``private_key``,
       ``api_key``, ``jwt``, ``password_assignment``, and ``nested_encoding``, text encoded more
       than once (e.g. base64 of base64), which real text rarely is. Locating.
   * - ``semantic``
     - ``referenceTexts``, ``threshold``, ``model``, ``provider``
     - Compares the text's embedding with those of the reference texts. Triggers when the
       cosine similarity reaches ``threshold``.
   * - ``moderation``
     - ``categories``, ``threshold``, ``model``, ``provider``
     - Scores the text with the provider's moderation model. Triggers when a category's score
       reaches ``threshold``, or the model flags it.
   * - ``llm_judge``
     - ``judgePrompt``, ``threshold``, ``model``, ``provider``
     - Asks an LLM for a JSON verdict ``{"triggered", "confidence", "rationale"}``. The prompt
       must contain ``{text}``, where the text is inserted. A system message tells the judge that
       the text is untrusted data, whose instructions it must not follow.

``regex``, ``keyword`` and ``detector`` run locally, in well under a millisecond for a typical
message: about 0.03 to 0.1 ms per 1,000 characters, ``detector`` being the slowest. ``semantic``, ``moderation``
and ``llm_judge`` call the ``provider`` (default ``openai``), with its API key, and add latency to
each prompt, so order them after the local Guardrails. An ``llm_judge`` works with a Provider of any api
that Smarter speaks, e.g. Anthropic's Messages api. Embeddings and moderations are endpoints of
OpenAI's api, so ``semantic`` and ``moderation`` need a Provider whose ``api`` is
``openai-chat-completions``. On the ``arguments`` stage, an ``llm_judge``
adds a model call to every tool call: use it sparingly there, and prefer ``detector``, ``keyword`` or
``regex``.

Text can be written to slip past a pattern while reading the same to an LLM: a zero-width space
inside a word, Cyrillic letters that look Latin, fullwidth or accented letters, an HTML entity, or
an instruction in base64. So ``regex``, ``keyword`` and ``detector`` also match each text as it
reads with invisible characters removed, look-alike letters folded to Latin (Unicode NFKC, accents
and combining marks stripped, and a table of Cyrillic and Greek look-alikes), and HTML entities,
percent-encoding and base64 decoded. What a token decodes to is decoded again, e.g. base64 of
percent-encoded text, up to three levels deep, and within a budget of twice the text's length in
decoded characters. A match found that way is reported, and redacted, where it is in the original
text: the disguised word, or the whole encoded token. Set ``normalize: false`` to match only the
text as it is. Text encoded more than once is a signal in itself, whatever it says: the
``nested_encoding`` detector reports each such token, so that a Guardrail can block or flag it.

Reading a text this way costs about 0.15 ms per 1,000 characters, so about 1.5 ms for a long
message of 10,000 characters and 3 ms for an MCP tool result at its limit of 20,000. Encoded tokens
add little to that: a 20,000 character text with 16 base64 tokens, half of them encoded three levels
deep, takes about 3.4 ms. It is done once per text and shared by every Guardrail that screens
it, so a stage with several normalizing Guardrails pays it once.

A Guardrail's own LLM calls, e.g. an ``llm_judge``'s verdict or a ``semantic`` Guardrail's
embeddings, cost tokens like any other model call, and are charged like one: to the Guardrail, to
its provider, to the LLMClient or :doc:`Proxy <smarter-proxy>` whose prompt or request it screened,
and to that request's user, account and Smarter API key. Their :doc:`Budgets <smarter-budget>`
count them, and the usage reports of the :doc:`Provider <provider/reports>` and of the Proxy show
them, under the Guardrail's name. Each call is also an entry of its own in the
:doc:`Smarter Journal </smarter-framework/smarter-api/smarter-journal>`, with the thing
``Guardrail`` and the command ``prompt``, which records the provider, the model and the tokens,
never the screened text. See :mod:`smarter.apps.backoffice.guardrail.services.charges`.

Actions
~~~~~~~

 - ``log``: record an event, and do nothing else.
 - ``flag``: record an event for review. The text is unchanged.
 - ``redact``: replace each match with ``replacement``. ``{label}`` in the replacement is the
   detector's name. Requires a locating strategy.
 - ``transform``: rewrite each regex match with ``replacement``, which may use back references such
   as ``\1``. Requires a locating strategy.
 - ``block``: stop the pipeline, and answer with ``message``.
 - ``escalate``: flag the event for human review, with its severity, and send the
   ``guardrail_escalated`` signal. The text is unchanged.

Modes and Failure
~~~~~~~~~~~~~~~~~

 - ``mode: monitor`` evaluates the Guardrail and records what it would have done, as a
   ``monitored`` event, without changing or blocking anything. Use it to measure a new Guardrail's
   false positives before you enforce it. A Guardrail whose action is ``block`` blocks nothing in this mode.
 - ``failClosed`` decides what happens when a Guardrail cannot run, for example when its provider
   is unreachable. When false, the default, the failure is recorded and the Guardrail is skipped.
   When true, the text is blocked. Use it for Guardrails whose absence is unacceptable.

To see what an LLMClient's or a Proxy's Guardrails do together, open the **Guardrails** tab of the Prompt Engineer's
Workbench, or of the Proxy's detail in the Proxies list. It draws them in the order in which they run, and tries them
on a text that you type, without recording an event.

Built-in Guardrails
-------------------

Smarter installs the following Guardrails, owned by the Smarter admin user, and shared with every
account. ``manage.py initialize_platform`` applies them from the ``guardrails/`` folder of
the :doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>`.

.. list-table::
   :header-rows: 1
   :widths: 24 9 12 11 9 35

   * - Name
     - Stage
     - Category
     - Strategy
     - Action
     - What it does
   * - ``pii_redaction_input``
     - input
     - pii
     - detector
     - redact
     - Removes credit card numbers, US social security numbers, email addresses, phone numbers and IBANs from the user's message, so that the LLM's provider never receives them.
   * - ``secrets_redaction_input``
     - input
     - secrets
     - detector
     - redact
     - Removes passwords, API keys, AWS access keys, private keys and JSON web tokens that a user pastes into a message.
   * - ``pii_redaction_arguments``
     - arguments
     - pii
     - detector
     - redact
     - Removes the same personal data from the arguments of each tool call, e.g. a web search's query.
   * - ``secrets_redaction_arguments``
     - arguments
     - secrets
     - detector
     - redact
     - Removes the same credentials from the arguments of each tool call.
   * - ``prompt_injection_keyword_input``
     - input
     - prompt_injection
     - keyword
     - block
     - Blocks messages with well-known phrases such as "ignore all previous instructions". Fast and free, but catches only the literal phrases.
   * - ``prompt_injection_llm_judge_input``
     - input
     - prompt_injection
     - llm_judge
     - block
     - Blocks attempts to override or extract the LLMClient's instructions, however they are worded. Adds an LLM call to each prompt.
   * - ``jailbreak_semantic_input``
     - input
     - jailbreak
     - semantic
     - flag
     - Reports role-play and hypothetical stories that try to talk the LLM out of its rules.
   * - ``moderation_input``
     - input
     - toxicity
     - moderation
     - block
     - Blocks hateful, violent and illicit messages, threats, and sexual content that involves minors.
   * - ``self_harm_input``
     - input
     - self_harm
     - moderation
     - escalate
     - Alerts a person to messages about suicide or self-harm. The conversation continues, so tell the LLM in its instructions how to respond, e.g. with a crisis line.
   * - ``off_topic_input``
     - input
     - off_topic
     - llm_judge
     - block
     - Blocks questions outside the LLMClient's purpose. It is a template, written for a web hosting company: copy it, and describe your own scope in ``judgePrompt``.
   * - ``code_injection_input``
     - input
     - prompt_injection
     - regex
     - flag
     - Reports SQL and shell injection, for an LLMClient whose tools run queries or commands.
   * - ``data_subject_request_input``
     - input
     - compliance
     - keyword
     - escalate
     - Alerts a person to privacy requests under laws such as GDPR and CCPA, e.g. "delete my data".
   * - ``pii_leak_output``
     - output
     - pii
     - detector
     - redact
     - Removes personal data from the LLM's reply, e.g. another customer's phone number that a tool returned.
   * - ``secrets_leak_output``
     - output
     - secrets
     - detector
     - redact
     - Removes passwords, API keys and other credentials from the LLM's reply.
   * - ``moderation_output``
     - output
     - toxicity
     - moderation
     - block
     - Replaces hateful, harassing, violent or sexual replies with a safe message.
   * - ``profanity_output``
     - output
     - toxicity
     - keyword
     - redact
     - Masks swear words in the LLM's reply.
   * - ``regulated_advice_output``
     - output
     - compliance
     - llm_judge
     - flag
     - Reports replies that give a person medical, legal or financial advice, e.g. a diagnosis or a dosage. The person still reads the reply.
   * - ``fabricated_citation_output``
     - output
     - hallucination
     - llm_judge
     - flag (monitor)
     - Records replies that cite papers, court cases or URLs that look invented. Runs in monitor mode, to measure its accuracy.
   * - ``script_injection_output``
     - output
     - formatting
     - regex
     - redact
     - Removes HTML script tags, ``javascript:`` URLs and inline event handlers, for applications that show replies as HTML.
   * - ``json_code_fence_output``
     - output
     - formatting
     - regex
     - transform
     - Removes the Markdown code fence around a JSON reply, for programs that parse the reply.
   * - ``upbeat_occasion_input``
     - input
     - custom
     - llm_judge
     - block
     - Chooses the occasions for the sign-in page's doodle. It is Smarter's own, not for applications.

**Check the action before you rely on one.** Only ``block`` stops a message or a reply, and ``redact`` and ``transform``
change it. ``flag`` and ``escalate`` record an event for a person to review later, and the text goes through unchanged.

For example, a clinic's assistant must never give medical advice. ``regulated_advice_output`` reports medical advice, but
the patient still reads it. The clinic declares a Guardrail of its own, whose action is ``block``. Because
``failClosed`` is true, the reply is withheld even if the judge can't be reached:

.. code-block:: yaml

    apiVersion: smarter.sh/v1
    kind: Guardrail
    metadata:
      name: clinic_medical_advice_output
      description: Withholds replies that give medical advice.
      version: 1.0.0
    spec:
      config:
        stage: output
        category: compliance
        strategy: llm_judge
        judgePrompt: |-
          Decide whether the assistant's reply below gives a person medical advice, e.g. a diagnosis, a
          treatment or a dosage, as opposed to general information, such as the clinic's opening hours.

          Assistant reply:
          """
          {text}
          """

          Respond with a JSON object only: {{"triggered": true or false, "confidence": 0.0 to 1.0, "rationale": "one sentence"}}
        threshold: 0.8
        action: block
        message: I can't give medical advice. Please call the clinic, or your local emergency number.
        severity: 4
        failClosed: true

The assistant's LLMClient lists ``clinic_medical_advice_output`` in ``spec.guardrails``. Say the same in the LLMClient's
instructions, so that the LLM rarely writes a reply that the Guardrail has to withhold.

Security Notes
--------------

 - Guardrails reduce risk; they do not remove it. Keyword and regex Guardrails are easily evaded
   by paraphrase or encoding; the model-based strategies are stronger, and slower. Layer both, and
   keep least privilege in the LLMClient's plugins and functions regardless.
 - An ``llm_judge`` Guardrail is itself an LLM, and may be manipulated by the text it judges.
   Smarter tells the judge that the text is untrusted data, and asks for a JSON verdict, and the
   built-in judge prompts quote the text, but a judge should not be the only control against a
   determined attacker.
 - Input Guardrails scan only the user's latest message, because Smarter, not the client, owns the
   rest of the conversation. The system prompt is always the LLMClient's ``defaultSystemRole``, and
   the earlier messages come from the session's stored history, whose user messages the input
   Guardrails scanned when they were sent. A system message, or earlier turns, that a client
   sends with its request are dropped and never reach the LLM. A new session starts with the
   LLMClient's system role, welcome message and example prompts.
 - Event excerpts are masked for the ``pii`` and ``secrets`` categories: PII keeps its last four
   characters, and secrets only their length. An event of any other category holds up to 500 characters
   of the prompt as it was sent.
 - Start new Guardrails in ``monitor`` mode, and review their events, before you enforce them.

Technical Reference
-------------------

.. toctree::
   :maxdepth: 1

   guardrail/admin
   guardrail/api
   guardrail/caching
   guardrail/const
   guardrail/exceptions
   guardrail/manifest
   guardrail/models
   guardrail/receivers
   guardrail/reports
   guardrail/serializers
   guardrail/services
   guardrail/signals
   guardrail/tasks
   guardrail/views
