Smarter Proxy
=============

Overview
--------

The Smarter Proxy is one checkpoint between every AI application in your organization and every LLM provider that
they call, such as OpenAI, Anthropic and Google Gemini. Smarter holds the provider accounts' API keys, enforces
budgets, screens prompts and answers with guardrails and content moderation, keeps a record of every request, and
reports what each team spends, as it is spent. Your applications keep working as they are: each one changes only
the address that it calls and the key that it sends.

.. figure:: /_static/proxy/one-route.svg
   :alt: Lines from four teams, Marketing, Customer support, Finance and Engineering, converge on the Smarter Proxy,
         which holds the keys, budgets, usage and access in one place, then continue to the LLM providers: OpenAI,
         Anthropic, Google Gemini and self-hosted models.
   :width: 100%

   Every team's AI traffic takes one route, through the Smarter Proxy.

**You can install Smarter for the Proxy alone.** It is on from the first login, and it needs nothing else from the
platform: no LLMClients, plugins or manifests to write. Add your providers' API keys, give each team or application
a Smarter API key, and point its SDK at the Proxy. See `Deploying the Proxy on Its Own`_. Smarter is free,
open-source software that runs on a laptop for a trial, and on Kubernetes in your own cloud account or data center
for production, so you depend on no managed service, subscription or vendor. If you would rather not run it yourself,
a Smarter hosting partner can: see the :ref:`hosting options <smarter-hosting-options>`.

This page is the reference for IT teams. `Getting Started With Smarter Proxy Service <https://blog.smarter.sh/2026/12/09/getting-started-smarter-proxy/>`__
explains the Proxy for the managers who decide on it.

Callers use the provider's own SDK, unchanged. They set the SDK's base URL to the Proxy's URL, and use a Smarter API
key in place of the provider's. Smarter forwards each request to the provider as it is, adds the provider's API key,
and returns the provider's response as it is, including streams. The provider's key never leaves Smarter, so it is
never distributed to developers, applications or CI pipelines, and it can be rotated in one place.

What You Control
----------------

Because every request passes through it, the Proxy gives an organization control of its AI spending, of which
providers and endpoints its teams use, and of what data goes out and comes back, with a permanent record of all of it.

.. figure:: /_static/proxy/controls.svg
   :alt: Two columns of cards. Under Cost: budgets, cost transparency, and provider consolidation. Under Control:
         provider control, access control and usage control. Below both: guardrails and content moderation on
         every prompt and answer, and an audit trail of every request in the Smarter Journal.
   :width: 100%

- **Smarter API keys** in place of provider keys. A Proxy's own keys may call that Proxy and nothing else, and each
  can have a budget and an expiry of its own, and be revoked. See `Authentication`_.
- **Budgets that stop spending**, not only report it. A :doc:`Budget <smarter-budget>` caps what a Proxy, an
  account, a user or an API key may spend, per hour, day, week or month, in dollars or tokens. At the limit, requests
  are refused until the period renews or the budget is raised. See `Usage and Budgets`_.
- **Cost transparency.** The tokens of each request, as the provider reports them, are charged to the Proxy, the
  caller, the caller's account and their API key, and reported in the web console. See `Usage Reports`_.
- **Provider consolidation.** One account and one bill per provider, owned by the organization rather than by the
  team that signed up first, which also puts the organization in a stronger position when it negotiates.
- **Path restrictions**, e.g. to allow chat completions and embeddings, but not the provider account's files,
  fine-tuning jobs, batches or settings.
- **Guardrails and content moderation.** One set of :doc:`Guardrails <smarter-guardrail>` in front of every AI
  vendor: they screen each prompt before it reaches the provider, and each answer before it reaches the caller.
  Teams can't get around them by switching providers or models. See `Guardrails`_.
- **An audit trail.** Every request, including the ones that Smarter refuses, is written to the Smarter Journal:
  who sent it, when, to which provider and model, what it cost, and, by default, the prompt and the answer word for
  word. See `The Journal`_.

.. note::

   The Smarter Proxy is included in v0.16.0 and later. It is enabled by default. Set the
   environment variable ``SMARTER_APP_PROXY_ENABLE=false`` to disable it.

.. seealso::

   - `Getting Started With Smarter Proxy Service <https://blog.smarter.sh/2026/12/09/getting-started-smarter-proxy/>`__: what
     the Proxy does for an organization, and a sensible first month.
   - :doc:`Shadow AI <../case-studies/shadow-ai>`: a case study of an organization that put its existing AI
     projects behind Proxies without stopping any of them.
   - :doc:`Smarter Provider <smarter-provider>`: a Proxy forwards to a Provider's API.
   - :doc:`Smarter Secret <smarter-secret>`: a Proxy's provider API key is a Secret.
   - :doc:`Smarter API keys <smarter-authtoken>`: callers authenticate with one.
   - :doc:`Smarter Guardrail <smarter-guardrail>`: a Proxy's guardrails screen its traffic.
   - :doc:`Smarter Budget <smarter-budget>`: a budget's limit refuses a Proxy's requests.

How It Works
------------

A Proxy's URL is ``https://<your Smarter platform>/api/v1/proxy/<proxy name>/``. Everything after it is a path
relative to the Proxy's base URL, so that, e.g., ``POST .../api/v1/proxy/openai/chat/completions`` is forwarded to
``POST https://api.openai.com/v1/chat/completions``. Smarter takes six steps, in order, on every request:

.. figure:: /_static/proxy/six-steps.svg
   :alt: From your application to the LLM provider and back: 1, who is calling: the caller's Smarter API key; 2, is
         it allowed: an active Proxy, an allowed path, budget left; 3, check the prompt: input guardrails screen what
         goes out; 4, proxy the call: Smarter sends it with the provider's API key; 5, check the answer: output
         guardrails screen what comes back; 6, record it: a journal entry, and the tokens charged.
   :width: 100%

1. **Who is calling?** Smarter authenticates the caller's Smarter API key, and finds the Proxy by name: the caller's
   own Proxy, else their account's, else the built-in one.
2. **Is it allowed?** It refuses the request if the Proxy is inactive, the path is not one of its ``allowedPaths``,
   or a budget forbids it.
3. **Check the prompt.** It runs the Proxy's input guardrails on the caller's latest message. A guardrail that
   blocks it refuses the request, which never reaches the provider. See `Guardrails`_.
4. **Proxy the call.** It removes the caller's credentials, cookies, and connection headers, adds the Proxy's
   ``headers`` and the provider's API key from the Proxy's Secret, and sends the request to ``<baseUrl><path>``,
   with the query string as it is, and the body as it is, or as the guardrails redacted it.
5. **Check the answer.** The Proxy's output guardrails screen the provider's answer, then Smarter returns the
   provider's status, headers and body. Server-sent event streams are streamed.
6. **Record it.** It reads the token usage from the response, or from the stream as it ends, and charges it, with
   the tokens of the guardrails' own LLM calls, and writes the request to the journal.

Nothing reaches a provider that hasn't passed the first three steps, and nothing reaches your application that
hasn't passed the fifth. Errors of the provider, e.g. a 429 rate limit, are returned to the caller as they are.

.. _smarter-proxy-deploying:

Deploying the Proxy on Its Own
------------------------------

An organization can put its AI traffic behind the Proxy in its first month, one application at a time, without
stopping any of them. Start with one AI vendor and one willing team, then widen:

1. **Install Smarter.** Follow the :doc:`Quick Start Guide <../smarter-platform/installation/quick-start>` to run it
   on a laptop in about ten minutes, then the
   :doc:`production deployment <../smarter-platform/installation/production-deployment>` guide to run it on
   Kubernetes, in your own cloud account or data center, where it scales automatically. Or have a
   `Smarter hosting partner <https://smarter.sh/partners>`__ host it for you:
   `Smarter Hosting Options <https://blog.smarter.sh/2026/12/12/smarter-hosting-options/>`__ compares the choices.
2. **Connect your providers.** Put each provider's API key in the platform's environment, e.g.
   ``SMARTER_APP_PROVIDER_OPENAI_API_KEY`` or ``SMARTER_APP_PROVIDER_ANTHROPIC_API_KEY`` in the ``.env`` file of the
   Quick Start, and Smarter applies a built-in Proxy for each one. See `Built-in Proxies`_. To use another API key,
   base URL or set of paths, apply a Proxy of your own instead. See `Creating a Proxy`_.
3. **Give each team or application a key.** Issue it a Smarter API key in the **API Keys** tab of the Proxy's
   detail, on the web console's **Proxies** page, with an expiry if you like. Each key is scoped to its Proxy. See
   `Authentication`_.
4. **Set budgets.** Attach a :doc:`Budget <smarter-budget>`, e.g. a monthly one, to each key, or to an account or the
   Proxy itself. See `Usage and Budgets`_.
5. **Set organization-wide guardrails.** Name the :doc:`Guardrails <smarter-guardrail>` that screen every prompt
   and answer, e.g. for personal data, leaked secrets, prompt injection and content moderation, in your Proxy's
   ``spec.guardrails``. See `Guardrails`_.
6. **Move one application.** Change its SDK's base URL and API key (see `Calling a Proxy`_), then watch its spending
   in the Proxy's **Reports** tab and its requests in the **History** tab and the journal.
7. **Roll out to the rest.** Move the other applications, then rotate the provider API keys that they used to hold,
   at each provider, so that the Proxy is the only way left to reach it.

Each Proxy, Secret, Budget and Guardrail is declared in a short YAML manifest, so a change to any of them can go
through the same review as the rest of your infrastructure.

Calling a Proxy
---------------

Smarter includes a built-in Proxy for each of its built-in Providers that has an API key. Every
account may use them. See `Built-in Proxies`_. To list the Proxies that you may use:

.. code-block:: console

   smarter get proxies

   curl -H "Authorization: Bearer $SMARTER_API_KEY" https://platform.smarter.sh/api/v1/proxy/

Then point the provider's SDK at a Proxy, with your Smarter API key.

**OpenAI**, and OpenAI-compatible APIs:

.. code-block:: python

   from openai import OpenAI

   client = OpenAI(
       base_url="https://platform.smarter.sh/api/v1/proxy/openai/",
       api_key=SMARTER_API_KEY,
   )
   response = client.chat.completions.create(
       model="gpt-6-luna",
       messages=[{"role": "user", "content": "Hello!"}],
   )

**Anthropic**. The SDK adds ``/v1/`` to its paths, so the ``anthropic`` Proxy's base URL does not
include it:

.. code-block:: python

   from anthropic import Anthropic

   client = Anthropic(
       base_url="https://platform.smarter.sh/api/v1/proxy/anthropic/",
       api_key=SMARTER_API_KEY,
   )
   message = client.messages.create(
       model="claude-sonnet-4-6",
       max_tokens=1024,
       messages=[{"role": "user", "content": "Hello!"}],
   )

**Google Gemini**:

.. code-block:: python

   from google import genai

   client = genai.Client(
       api_key=SMARTER_API_KEY,
       http_options={"base_url": "https://platform.smarter.sh/api/v1/proxy/googleai/"},
   )
   response = client.models.generate_content(model="gemini-2.5-flash", contents="Hello!")

**curl**:

.. code-block:: console

   curl https://platform.smarter.sh/api/v1/proxy/openai/chat/completions \
     -H "Authorization: Bearer $SMARTER_API_KEY" \
     -H "Content-Type: application/json" \
     -d '{"model": "gpt-6-luna", "messages": [{"role": "user", "content": "Hello!"}]}'

Creating a Proxy
----------------

Create your own Proxy to use your own provider API key, another base URL, or other path
restrictions. First, create a Secret with the provider's API key, then apply a Proxy manifest
that names it:

.. code-block:: yaml

   apiVersion: smarter.sh/v1
   kind: Proxy
   metadata:
     name: my_anthropic
     description: Anthropic's Messages API, with our team's API key.
     version: 1.0.0
   spec:
     provider: anthropic                # the name of a Provider
     apiKey: my_anthropic_api_key       # the name of a Secret of your account
     baseUrl: https://api.anthropic.com/
     auth:
       header: x-api-key
       scheme: ""
     headers:
       anthropic-version: "2023-06-01"
     allowedPaths:
       - v1/messages
       - v1/messages/count_tokens
       - v1/models
       - v1/models/*
     timeout: 300
     isActive: true

.. code-block:: console

   smarter apply -f my-anthropic-proxy.yaml
   smarter describe proxy my_anthropic

A Proxy is shared, read-only, with every user of its owner's account: each of them may call
it, and only its owner may change or delete it.

``smarter describe`` reports the Proxy's URL, the base URL that it forwards to, and the name of
the Secret whose API key it sends. ``smarter manifest proxy`` prints an example manifest. In the
web console, Proxies are listed under **Proxies**, with each one's URL, where they can be cloned,
renamed and deleted, and their URLs copied. A Proxy's detail has an **Example** tab: a ``curl``
command that calls one of its paths with the provider's native request, for its Provider's default
model, and a Smarter API key in ``$SMARTER_API_KEY``.

Manifest Reference
------------------

.. list-table::
   :header-rows: 1
   :widths: 20 15 65

   * - Field
     - Default
     - Description
   * - ``spec.provider``
     - required
     - The name of a :doc:`Provider <smarter-provider>` that you may use, e.g. a built-in one.
   * - ``spec.apiKey``
     - the Provider's
     - The name of the Secret that contains the provider's API key. It must belong to your
       account. If it is not set, the Provider's API key is used, if it belongs to your account.
   * - ``spec.baseUrl``
     - the Provider's
     - The base URL of the provider's API, to which paths are appended, e.g.
       ``https://api.openai.com/v1/``.
   * - ``spec.auth.header``
     - ``Authorization``
     - The header in which the provider expects its API key: ``Authorization`` for OpenAI and
       OpenAI-compatible APIs, ``x-api-key`` for Anthropic, ``x-goog-api-key`` for Google Gemini,
       ``api-key`` for Azure OpenAI.
   * - ``spec.auth.scheme``
     - ``Bearer``
     - The prefix of the API key in the header. Empty for none, e.g. for ``x-api-key``.
   * - ``spec.headers``
     - none
     - Headers added to every request, e.g. ``anthropic-version``. They replace the caller's
       headers of the same name. Credential, cookie, host and connection headers are not allowed.
   * - ``spec.allowedPaths``
     - all paths
     - Glob patterns of the paths, relative to the base URL, that callers may use, e.g.
       ``chat/completions`` or ``models/*``. ``*`` also matches ``/`` and ``:``, so ``models/*``
       matches ``models/gemini-2.5-flash:generateContent``. Paths that would leave the base URL,
       e.g. with ``..``, are always refused.
   * - ``spec.timeout``
     - ``120``
     - The most seconds, up to 600, to wait for the provider's response.
   * - ``spec.isActive``
     - ``true``
     - An inactive Proxy refuses every request.
   * - ``spec.journalBodies``
     - ``true``
     - Whether the journal entry of each request keeps its prompt and the provider's completion.
       Set it to ``false`` to keep only the method, path, status and token usage. See
       `The Journal`_.
   * - ``spec.customDomain``
     - none
     - The name of a :doc:`CustomDomain <smarter-custom-domain>` of your account, e.g.
       ``llm_example_com``, on which the Proxy is also served, at ``https://<name>.<domain>/``. See
       `Custom Domains`_.
   * - ``spec.guardrails``
     - none
     - The names of the :doc:`Guardrails <smarter-guardrail>` that screen the Proxy's requests
       and answers, e.g. ``pii_redaction_input``. Each must be yours, or shared with you, such as
       Smarter's built-in guardrails. See `Guardrails`_.

Unknown fields are refused, to catch typos.

.. _smarter-proxy-guardrails:

Guardrails
----------

A Proxy's ``spec.guardrails`` puts :doc:`Guardrails <smarter-guardrail>`, the same ones that
protect an LLMClient's prompts, in front of a provider's API. Because every request of every SDK
passes through the Proxy, an organization can put one consistent set of rules in front of every
AI vendor: PII redaction, prompt injection and jailbreak detection, content moderation, an LLM
judge of its own policy, and so on.

.. code-block:: yaml

    spec:
      provider: anthropic
      guardrails:
        - pii_redaction_input
        - prompt_injection_keyword_input
        - moderation_output

- **Input guardrails** run on the caller's latest user message, after the Proxy's authentication,
  allowed paths and budgets, and before the provider is called. They don't screen the system
  prompt, nor the earlier turns of the conversation, which were screened when they were new. A
  guardrail that blocks the message refuses the request with a 400 Bad Request, whose body is in
  the provider API's own error format, so that the provider's SDK raises it like any request that
  the provider refuses. The request never reaches the provider, and costs nothing. A guardrail
  that redacts the message changes it in the request that is sent.
- **Output guardrails** run on the provider's answer before it is returned: a block replaces it
  with the same error, and a redaction is written into it. Only successful answers are screened:
  a provider's error is returned as it is. The tokens of a blocked answer are still charged,
  since the provider was paid for them.
- **Streamed answers** (``"stream": true``) are screened whole. When the Proxy has output
  guardrails, Smarter reads the provider's stream to its end, screens it, and only then returns
  it, as one server-sent event stream, so that a blocked or redacted answer never reaches the
  caller, even where the text that a guardrail matches is split across the stream's events. The
  cost is latency: the caller's first token arrives when the provider's last one does, as if the
  answer had not been streamed. A Proxy with input guardrails only still streams the answer as
  it arrives. A redacted stream keeps the provider's events, with the redacted text in the first
  piece of each answer and the other pieces emptied, so that the SDK, which adds the pieces up,
  gets the redacted text.
- **Every intervention is recorded** as a guardrail event, as for an LLMClient, with the Proxy,
  and the caller's account and Smarter API key. Flagged and escalated events await review in the
  Smarter admin, with those of LLMClients, and a Guardrail's events, at
  ``/api/v1/guardrails/<id>/events/``, name the Proxy whose traffic triggered each one. A
  blocked request is also in the Proxy's journal and usage reports, with its 400 status.
- **The guardrails' own LLM calls are charged** like the relayed request: the tokens of an LLM
  judge, or of the embeddings of a semantic guardrail, are charged to the Proxy, the caller, their
  account and their API key, priced by the guardrail's provider.

The guardrails screen the APIs that carry a conversation, wherever the Proxy's base URL puts them:

.. list-table::
   :header-rows: 1
   :widths: 30 35 35

   * - Path
     - The caller's message
     - The answer
   * - ``chat/completions``
     - the latest ``user`` message's ``content``, a string or ``text`` parts
     - each choice's ``message.content`` and ``refusal``; a stream's ``delta.content``
   * - ``completions``
     - ``prompt``, a string or a list of strings
     - each choice's ``text``
   * - ``responses``
     - ``input``, a string, or the latest ``user`` message's ``input_text`` parts
     - each message's ``output_text`` and ``refusal`` parts; a stream's
       ``response.output_text.delta`` events, and those that repeat the whole text
   * - ``messages`` (Anthropic)
     - the latest ``user`` message's ``content``, a string or ``text`` blocks
     - each ``text`` block; a stream's ``text_delta`` events
   * - ``models/<model>:generateContent``, ``:streamGenerateContent`` (Gemini)
     - the latest ``user`` content's ``parts``
     - each candidate's ``parts``, in a stream with ``alt=sse`` or a JSON array

Other paths, e.g. ``embeddings``, ``models`` or ``messages/count_tokens``, are relayed
unscreened.

Custom Domains
--------------

A Proxy can also be served on a domain of your own, so that your users' SDKs call, e.g.,
``https://openai.llm.example.com/`` rather than ``https://api.example.com/api/v1/proxy/openai/``.
Register and verify the domain as a :doc:`CustomDomain <smarter-custom-domain>`, then name it in
the Proxy's ``spec.customDomain``, or choose it under **Custom domain** in the Details tab of the
Proxy's detail in the web console, which lists your account's CustomDomains. Only the Proxy's
owner may change it: clone a built-in Proxy to give it a domain.

.. code-block:: yaml

    spec:
      provider: openai
      customDomain: llm_example_com

The Proxy's custom host is ``<name>.<domain>``, with its name made RFC 1034 compliant, so the
Proxy ``my_openai`` on ``llm.example.com`` answers at ``https://my-openai.llm.example.com/``. The
root of the custom host is the provider's base URL: ``https://openai.llm.example.com/chat/completions``
is forwarded to ``https://api.openai.com/v1/chat/completions``, exactly as
``/api/v1/proxy/openai/chat/completions`` is, with the same Smarter API key, allowed paths, budgets
and journal. Both urls keep working.

- Several Proxies may share a domain, e.g. ``openai.llm.example.com`` and
  ``anthropic.llm.example.com``. Two resources whose names make the same host, e.g. a Proxy and
  an LLMClient both named ``support``, cannot share one: the second is refused when it is applied.
- The CustomDomain must belong to your account. The console saves it through the web console api
  ``/api/web/proxy/custom-domain/<proxy id>/``: ``GET`` lists the CustomDomains that the Proxy may
  have, ``POST`` with ``{"customDomain": "<name>"}``, or ``null``, sets or removes it, with the same
  rules as the manifest.
- Once the domain is verified, Smarter creates the host's DNS record, in the domain's own zone, and
  its ingress, with a TLS certificate of its own, issued by the domain's certificate issuer. A
  Proxy applied to a domain that is not verified yet is served on it as soon as the domain is.
  ``describe`` then reports the custom url as ``status.url``.
- Renaming a Proxy, removing its ``customDomain`` or deleting it removes its old host's DNS
  record, ingress and certificate.
- A CustomDomain cannot be deleted while a Proxy uses it.

Authentication
--------------

Callers authenticate with a :doc:`Smarter API key <smarter-authtoken>`, in any of the headers
that LLM SDKs send their API key in, so that each SDK works unchanged:

- ``Authorization: Bearer <key>``: OpenAI, and OpenAI-compatible SDKs. ``Authorization: Token <key>``,
  as for the rest of the Smarter API, also works.
- ``x-api-key: <key>``: Anthropic.
- ``x-goog-api-key: <key>``: Google Gemini.
- ``api-key: <key>``: Azure OpenAI.

A key may be scoped to one Proxy, so that it calls that Proxy and nothing else: the Proxy's
own keys. Issue them in the web console, in the **API Keys** tab of the Proxy's detail on the
**Proxies** page, with an optional expiry. The token of a new key is shown once, with an example
of the provider's SDK that uses it. The tab also shows each key's usage over the last 30 days, and
its budgets, and revokes, activates and deletes keys. A Proxy's key is refused by every other
Proxy, and by the rest of the Smarter API. Deleting the Proxy deletes its keys.

None of them is forwarded to the provider. The web console's session does not authenticate
``/api/v1/proxy/``, so that other web sites cannot use it on a signed-in user's behalf.

The web console's Prompt Passthrough page
-----------------------------------------

The web console's **Prompt Passthrough** page, at ``/proxy/passthrough/``, sends a provider's
native request through a Proxy, from the browser, and shows the provider's response as it is.
Pick a Proxy and one of its allowed paths, and the page fills in a request in that provider's
own format: OpenAI-style ``chat/completions``, Anthropic's ``v1/messages``, Cohere's ``v2/chat``
or Gemini's ``generateContent``. It is in the console while ``SMARTER_APP_PROXY_ENABLE`` is
true.

The page sends its requests to ``/api/web/proxy/passthrough/<proxy name>/<path>``, which is
authenticated by the console's session and its CSRF token instead of an API key, and lists the
Proxies that the user may use with the Proxy list page's own api, ``/api/web/proxy/listview/``. Smarter forwards only the
request's ``Content-Type`` and ``Accept`` headers, never the browser's cookies or other
headers, and otherwise treats the request exactly as one sent to ``/api/v1/proxy/``: the same
Proxies, allowed paths, limits and errors.

Errors
------

Errors of Smarter's own are JSON, in the shape that the OpenAI and Anthropic SDKs report:
``{"error": {"message": "...", "type": "smarter_proxy_error", "code": "..."}}``.

.. list-table::
   :header-rows: 1
   :widths: 10 25 65

   * - Status
     - Code
     - Meaning
   * - 400
     - ``content_filter``
     - A guardrail blocked the request, or the provider's answer. The body is in the provider API's
       own error format: see `Guardrails`_.
   * - 401
     -
     - The Smarter API key is missing, invalid or inactive.
   * - 402
     - ``budget_exceeded``
     - A budget's resource lock forbids charges to the Proxy, the caller, or their account.
   * - 403
     - ``proxy_inactive``
     - The Proxy's ``isActive`` is false.
   * - 403
     - ``path_not_allowed``
     - The path is not one of the Proxy's ``allowedPaths``, or would leave its base URL.
   * - 404
     - ``proxy_not_found``
     - You may use no Proxy of that name.
   * - 502
     - ``upstream_unreachable``
     - The provider cannot be reached.
   * - 503
     - ``proxy_misconfigured``
     - The Proxy has no base URL or API key, its API key Secret is expired or belongs to another
       account, or its base URL is not on the public internet.
   * - 504
     - ``upstream_timeout``
     - The provider did not respond within the Proxy's ``timeout``.

Each response that Smarter forwards has an ``X-Smarter-Proxy`` header, with the Proxy's name.

Security
--------

- **Provider API keys never leave Smarter.** They are read from their Secret for each request,
  and are never logged, returned, or shown in manifests, where Secrets are named, not revealed.
- **A Proxy may only send its own account's Secrets.** Otherwise anyone could write a Proxy
  that sends another account's API key, e.g. the platform's, to a base URL of their choosing.
  This is checked when the manifest is applied, and again for each request. So a clone of a
  built-in Proxy needs a ``spec.apiKey`` of your own.
- **Proxies cannot reach Smarter's internal network.** A base URL whose host is a private,
  loopback or link-local address, e.g. a cloud metadata service, is refused, unless a superuser
  owns the Proxy, e.g. to forward to an LLM inside the cluster.
- **Redirects are not followed**, so the provider's API key is only ever sent to the base URL.
- **The caller's credentials, cookies and address** (``X-Forwarded-For`` and the like) are not
  forwarded, and the provider's cookies are not returned.
- **The built-in Proxies allow only inference endpoints**, so that the platform's provider
  accounts' files, fine-tuning jobs, batches and settings cannot be reached through them.

Usage and Budgets
-----------------

Smarter reads the token usage that the provider reports in each response: ``usage`` (OpenAI,
Anthropic, Cohere v2), ``usageMetadata`` (Google Gemini), or ``meta.billed_units`` (Cohere v1).
For a server-sent event stream, it reads the usage from the stream's events as they pass
through, e.g. OpenAI's final chunk with ``stream_options: {"include_usage": true}``, or
Anthropic's ``message_start`` and ``message_delta`` events. The usage is charged, as a
completion charge, to the Proxy, its Provider, the caller, the caller's account, and the API key
that the caller sent. The LLM calls of the Proxy's guardrails are charged the same way, and to the
guardrail too. See :doc:`smarter-guardrail`.

Before forwarding a request, Smarter checks that no budget's resource lock forbids charges to
any of them, and otherwise refuses it with 402. A budget attached to an API key, e.g. in the
Proxy's **API Keys** tab, caps what that one key may spend. Budgets are enforced, not only
reported: a team at its limit is paused until the budget's period renews, or until someone raises
it. A budget can also only warn instead. The web console's **Budgets** page shows each resource's
spending against its budget.

.. figure:: /_static/proxy/budgets.svg
   :alt: Sample figures. Marketing has spent 1,240 of 2,000 dollars, Support 4,400 of 5,000, Finance 340 of 1,000,
         and Engineering has reached its limit: its requests are refused until next month, or until its budget is
         raised.
   :width: 100%

   Sample figures: four teams' monthly budgets against their spending.

Usage Reports
~~~~~~~~~~~~~

The Proxy's **Reports** and **History** tabs, in its detail in the web console, report every request that it
forwarded, refused or could not forward. Nothing is recorded for the reports alone: they read what Smarter keeps
anyway. The requests, whether they failed, their statuses, who sent each one and with which Smarter API key, are the
Proxy's entries in `The Journal`_. The tokens and their cost are the Proxy's charges, the same that budgets count,
which include the LLM calls of the Proxy's guardrails, e.g. an LLM judge's. Each request's charges carry the key of
its journal entry, so a report can say who made each charge, from which account, and with which key.

In the **Reports** tab, choose a report, set its range, by default the current billing period (this calendar month,
in UTC), and, as the report takes them, its granularity, the metric it ranks by, and its filters by user and by API
key, then run it. Each report is a document that **Print** prints alone, and each of its tables has a CSV download:

- **Usage by period**: a chart of the cost, tokens, requests or errors per day, week, month or
  year, and a row per period with its requests, errors, error rate, prompt, completion and total
  tokens, and cost, with the range's totals.
- **Top 10**: the ten users, API keys, accounts, models and days that rank first by cost,
  tokens, requests or errors. A Proxy has one Provider, so its models rank instead of providers.
- **Usage by API key**, **by user**, **by account** and **by model**: each one's
  usage over the range, costliest first. Requests sent without an API key, e.g. from the Prompt
  Passthrough page, are grouped as *No API key*.
- **Errors**: the failed requests and the error rate per period, the failures of each HTTP status,
  and the API keys and users whose requests failed, most failures first.

The **History** tab lists the same requests one by one, newest first: when, who, with which API
key, the method and path, the status, the model, the tokens, the cost and how long each took, or
only the ones that failed. Each row is one journal entry, with the tokens and cost of the request's charge to the
Proxy. It shows 50 at a time, and **Load more** fetches the next 50, so a Proxy
with many thousands of requests opens as fast as one with ten. It calls
``/api/web/proxy/reports/history/<proxy id>/``, whose ``nextCursor`` is the ``before`` of the next page.

Without a ``start`` and an ``end``, the api's range is the last 30 days, 12 weeks, 12 months or
5 years, up to today. Days are UTC
days, and weeks start on Monday. A request fails when its status is 400 or more, e.g. a 402 that a
budget refused, or a provider's 429.

Who sees what follows the account: an account's admins see every user and API key of their own
account, other users see only their own requests, and no report by user, and a superuser sees
everyone's, and the report by account. No account
sees another account's users or keys. The tab calls the web console api
``/api/web/proxy/reports/usage/<proxy id>/``, with the query string's ``granularity`` (``day``,
``week``, ``month`` or ``year``), ``start`` and ``end`` (``YYYY-MM-DD``), ``user`` (a user
profile id) and ``apiKey`` (a key id, or ``none``), each optional. Its JSON Schema is
``proxy-usage.schema.json``, which ``make proxy-usage-contract`` writes. See
:doc:`proxy/reports`.

The reports reach as far back as the journal does: its entries, and the charges of their requests, are kept for
``SMARTER_PLATFORM_JOURNAL_RETENTION_MONTHS`` months, 12 by default, then deleted together. A superuser's report,
without a user or API key filter, still counts the tokens and cost of every charge that the Proxy ever had, from the
hourly aggregated charges that budgets read, though no breakdown can name who made the older ones. While the journal
is off (the ``ENABLE_JOURNAL`` switch), requests are neither journaled nor joined to their charges, so that
superuser's totals are all that the reports have: no requests, errors, statuses, history or breakdowns.

Month-End Reports
~~~~~~~~~~~~~~~~~

On the 1st of each month, at 06:00 UTC, Smarter emails the month that just ended's usage of every
Proxy to its Proxy report distribution lists, as one PDF attachment: the month's totals, then its
usage by Proxy, by day, by account, by user, by API key and by model, and its errors by
HTTP status. It is built from the same journal entries and charges as the **Reports** tab, so both report the same
numbers. Each table lists at most the 100 costliest rows; days are never cut.

A superuser manages the lists in the Django admin, under **Proxy report distribution lists**: a
name, the recipients' email addresses (one per line, or separated by commas), whether it is
active, and an optional account. A list with an account receives that account's usage only; a list
without one receives the whole platform's, every account included. A list receives each month's
report once: it remembers the last month that it received, so a report that couldn't be sent is
sent the next time the reports run, and nobody gets a second copy. A new platform starts with one
list, ``smarter-admin``, which sends the whole platform's report to the platform's admin
(``SMARTER_PLATFORM_EMAIL_ADMIN``); ``initialize_platform`` creates it only while there are no
lists at all, so a list that you changed or deleted stays as you left it.

The ``send_month_end_reports`` management command sends the same reports on demand: by default for
the month that just ended, to every active list that hasn't received it.

.. code-block:: console

   python manage.py send_month_end_reports
   python manage.py send_month_end_reports --month 2026-11 --list finance --force
   python manage.py send_month_end_reports --dry-run

``--month`` (``YYYY-MM``) picks another month, ``--list`` one list by name, active or not,
``--force`` sends to lists that already received the month's report, and ``--dry-run`` builds the
reports without sending anything. The command fails when a list couldn't receive its report.

The Journal
-----------

While the :doc:`Smarter Journal <../smarter-platform/system-administration/costs-and-auditing/smarter-journal>`
is on, a Proxy journals every request it receives: those it forwards, whatever the provider's
status, those it refuses, e.g. with 403 for a path that is not allowed or 402 for a budget, and
those that never reach the provider. Each entry's thing is ``Proxy`` and its command is
``passthrough``, so ``GET /api/v1/journal/`` lists them beside the entries of the cli commands, under
the caller's name.

An entry's request document has the Proxy's name, the method, the path and the query string. Its
response document has the provider's status, the seconds that the request took, its content type,
and the token usage and model that it reported, or, for a request that failed, the error that the
caller received. A stream is journaled when it ends, or when the caller disconnects.

By default, both documents also keep the bodies: the prompt that the caller sent, and the
completion that the provider returned, as JSON, or, for a server-sent event stream, as the list of
its events' data. That is what makes the journal an audit trail of what each project sends to its
provider. Set the Proxy's ``spec.journalBodies`` to ``false`` to keep only the metadata, e.g. for a
Proxy whose prompts hold data that must not be stored twice.

The journal is built for long-term storage. When a dispute, an
audit, a regulatory inquiry or a lawsuit asks what was sent to an AI provider, by whom and when, the answer is a
record rather than recollection, in one place, rather than scattered across provider accounts that individual teams
opened. Its entries can be read in the web console, and exported with ``GET /api/v1/journal/``, e.g. to an archive
or an e-discovery system. An entry is kept for ``SMARTER_PLATFORM_JOURNAL_RETENTION_MONTHS`` months, 12 by default,
so export what must be kept longer.

Each entry also records the Proxy (its ``resource_locator``) and the caller's Smarter API key (its
``api_key_locator``), and its key is shared with the request's charges, as `Usage Reports`_ describes.

Credentials are never journaled. The provider's API key is in a header, and the journal keeps no
headers. Values of the bodies and of the query whose keys name a credential, e.g. ``api_key``,
``password`` or Gemini's ``key``, are replaced by ``********``. A body larger than 1 MiB, or one that
isn't text, e.g. audio, is kept only as its size.

Built-in Proxies
----------------

``manage.py initialize_platform`` applies a built-in Proxy for each built-in Provider whose API
key is configured, e.g. with the ``APP_PROVIDER_OPENAI_API_KEY`` environment variable. The Smarter admin owns
them, so every account may use them. A Proxy whose Provider or API key does not exist fails to
apply, and is reported without stopping the others. To apply them again, e.g. after adding an API
key:

.. code-block:: console

   python manage.py initialize_providers
   python manage.py load_from_github --url https://github.com/smarter-sh/example-manifests --include_kind Proxy

.. list-table::
   :header-rows: 1
   :widths: 20 20 60

   * - Proxy
     - SDK
     - Allowed paths
   * - ``openai``
     - OpenAI
     - chat/completions, completions, responses, embeddings, moderations, models
   * - ``anthropic``
     - Anthropic
     - v1/messages, v1/messages/count_tokens, v1/models
   * - ``googleai``
     - Google Gen AI
     - v1beta/models/\*, v1/models/\*, e.g. ``generateContent`` and ``embedContent``
   * - ``googleai_openai``
     - OpenAI
     - chat/completions, embeddings, models: Gemini's OpenAI-compatible API
   * - ``mistral``
     - Mistral, or OpenAI with ``.../v1/``
     - v1/chat/completions, v1/fim/completions, v1/embeddings, v1/moderations, v1/models
   * - ``cohere``
     - Cohere
     - v2/chat, v2/embed, v2/rerank, and their v1 equivalents, v1/models
   * - ``fireworks``
     - OpenAI
     - chat/completions, completions, embeddings, models
   * - ``togetherai``
     - Together, or OpenAI
     - chat/completions, completions, embeddings, models
   * - ``metaai``
     - Llama API, or OpenAI with ``.../compat/v1/``
     - v1/chat/completions, v1/moderations, v1/models, compat/v1/chat/completions

Their manifests are in the ``smarter/proxies/`` folder of the :doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>`, and are shown in
:doc:`proxy/manifest/example-manifests`.

The Rest of the Platform
------------------------

The Proxy is the first layer of the Smarter platform, and everything built above it inherits its credentials,
budgets, access controls, guardrails, reports and audit trail. Smarter is a platform for building governed,
production AI applications without writing code: people who aren't programmers describe an application in a short
manifest, with the data and tools it may reach and the guardrails that govern it, and deploy it with one command.
It is also a complete platform for teaching AI, used for corporate training and by universities and bootcamps, with
:doc:`23 ready-to-teach courses <../smarter-instructors/example-courses/index>`.

.. figure:: /_static/proxy/platform-layers.svg
   :alt: Five stacked layers, with the Proxy at the base. From the bottom: the Proxy and governance (keys, budgets,
         usage, access and audit); Guardrails (personal data, leaked secrets, prompt injection); knowledge and tools
         (APIs, SQL, web search, MCP and your documents); LLMClients (chat applications that pair any model with
         tools); Orchestrators (multi-agent workflows across applications).
   :width: 100%

   Everything above the Proxy inherits its controls.

- :doc:`Guardrails <smarter-guardrail>` screen every message to and from a model.
- Knowledge and tools, such as :doc:`plugins <smarter-llmtool>`, :doc:`MCP clients <smarter-mcpclient>` and
  :doc:`vectorstores <smarter-vectorstore>`, let applications answer from your own systems, without the AI provider
  ever holding their passwords.
- :doc:`LLMClients <smarter-llmclient>` pair any provider's model with that knowledge and those guardrails, and can
  be tested in the web console and embedded in a website or an intranet page.
- :doc:`Orchestrators <smarter-orchestrator>` make several LLMClients work together.

Technical Reference
-------------------

.. toctree::
   :maxdepth: 1

   proxy/api
   proxy/authentication
   proxy/caching
   proxy/const
   proxy/exceptions
   proxy/guardrails
   proxy/hosts
   proxy/journal
   proxy/middleware
   proxy/manifest
   proxy/models
   proxy/reports
   proxy/serializers
   proxy/services
   proxy/signals
   proxy/tasks
   proxy/views
