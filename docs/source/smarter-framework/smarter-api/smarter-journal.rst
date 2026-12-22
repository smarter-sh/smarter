Smarter Journal
===============

The Smarter Journal is the Smarter API's permanent record of what was asked and
what was answered. When it is enabled, every journaled API response is also
written to the journal as one entry: the HTTP request as Django received it, the
JSON response that Smarter sent back, the user who made the request, the
resource kind and command involved, and the HTTP status code.

This page describes the journal from the API's point of view: what it records,
what it adds to responses, how to turn it on, and how to plan for its storage.
For the platform administrator's view, see
:doc:`../../smarter-platform/system-administration/costs-and-auditing/smarter-journal`. For the Python classes, see
:doc:`../developer-reference/smarter-journal`.

Why a Journal
-------------

Organizations that run LLM applications often have to keep a record of them for
legal and regulatory reasons: which prompts were sent, which completions came
back, and who changed which resources and when. That record has to be kept for
years, and it has to be complete.

That kind of data is large, it grows with every request, and it is almost never
read. Prompt completions, manifests and error reports are big, loosely
structured JSON documents. Keeping them inside the normalized tables that run
the platform day to day would be expensive, and it would slow those tables down
as they grew. Online transaction processing (OLTP) databases such as MariaDB
are built for many small, structured reads and writes. They are a costly place
to keep years of bulky records that nobody queries.

The journal is designed around that workload:

- **Write once.** An entry is created as the response is built and is never
  updated by Smarter afterwards.
- **Read rarely.** Entries are retrieved one at a time by key or by date, for
  an audit or an investigation, or summed by the usage reports, never to
  serve a request.
- **Schema-light.** The request and response are stored as JSON documents, so
  the journal never needs a migration when a resource's manifest or a
  response's shape changes.
- **Separate from operational data.** Nothing in the platform reads the journal
  to serve a request; only the usage reports of Providers and Proxies read it,
  so it can be moved, archived or tiered to low-cost storage on its own
  schedule without affecting the running platform.

The journal is not Smarter's application log. Application logs and the Django
admin log are short-lived diagnostic tools that are routinely purged; see
:doc:`logging`. The journal is the auditable record.

What Is Journaled
-----------------

An API view takes part in the journal by returning a
:class:`~smarter.apps.core.journal.http.SmarterJournaledJsonResponse`, or its error
counterpart :class:`~smarter.apps.core.journal.http.SmarterJournaledJsonErrorResponse`,
instead of a plain Django ``JsonResponse``. All of the following do:

- **Every CLI command** under ``/api/v1/cli/``: ``apply``, ``delete``,
  ``deploy``, ``undeploy``, ``describe``, ``get``, ``logs``, ``validate``,
  ``example_manifest``, ``json_schema``, ``chat_config``, ``prompt``,
  ``status``, ``version``, ``whoami`` and ``resources``. Each resource kind's
  broker builds its responses with these classes, so every resource you manage
  through the :doc:`CLI <cli>` is covered.
- **Prompts** sent to an LLMClient, and prompts sent through the provider
  passthrough endpoint. See :doc:`chat`.
- **Proxy requests**: every request that a
  :doc:`Proxy </smarter-resources/smarter-proxy>` forwards, refuses or cannot forward, with the thing ``Proxy``
  and the command ``passthrough``.
- **A guardrail's own LLM calls**, e.g. an LLM judge's or a semantic guardrail's embeddings, each an entry of its
  own, with the thing ``Guardrail`` and the command ``prompt``. The entry holds which provider and model were called
  and the tokens that they used, never the text that was screened. See
  :doc:`/smarter-resources/smarter-guardrail`.
- **Errors**, including failed authentication. When the token authentication
  middleware rejects a request, its ``401`` response is journaled too, so the
  journal also records attempts that never reached a view. See
  :doc:`authentication` and :doc:`error-handling`.

Successful and failed requests are journaled the same way. An error entry holds
the error response, including the exception class, description and stack trace,
along with its status code.

Enabling the Journal
--------------------

The journal is off by default. It is controlled by the ``enable_journal``
switch, a `django-waffle <https://waffle.readthedocs.io/>`_ feature switch that
a superuser turns on or off in the Django admin console under **Waffle >
Switches**.

The switch is checked on every response, so the change takes effect
immediately, with no restart. While it is off, journaled responses still have
the standard response envelope described below, but nothing is written and no
journal key is returned.

The Journal Entry
-----------------

Each entry is one row of the
:class:`~smarter.apps.core.journal.models.SAMJournal` model:

.. list-table::
   :header-rows: 1
   :widths: 20 80

   * - Field
     - Contents
   * - ``key``
     - The entry's primary key: a random 64-character string, generated when
       the entry is created. It is also returned to the client in the
       response (see below).
   * - ``created_at``
     - When the entry was written. Indexed.
   * - ``user``
     - The authenticated user who made the request, or empty for an anonymous
       request. Indexed.
   * - ``thing``
     - The kind of resource the request acted on, such as ``LLMClient``,
       ``Guardrail`` or ``Secret``. The full list is
       :class:`~smarter.apps.core.journal.enum.SmarterJournalThings`.
   * - ``command``
     - What was done to it, such as ``apply``, ``delete`` or ``prompt``. The
       full list is :class:`~smarter.apps.core.journal.enum.SmarterJournalCliCommands`.
   * - ``request``
     - The HTTP request as a JSON document: the URL, method, path, query
       parameters (``GET``), form data (``POST``), an allowlist of its headers
       and server metadata (``META``), its ``body``, encoding and content type.
       Authenticated requests also record the username.
   * - ``response``
     - The complete JSON body that was sent to the client.
   * - ``status_code``
     - The HTTP status code of the response.
   * - ``resource_locator``
     - The record locator of the resource that the request was sent to, e.g. ``llmclient-12``, ``proxy-3`` or
       ``guardrail-7``, or empty for a request that was sent to no one resource, such as a cli command. Indexed.
   * - ``api_key_locator``
     - The record locator of the Smarter API key that authenticated the request, or empty, e.g. for a web
       console session's. Indexed.

A request that costs tokens, i.e. an LLMClient's prompt, a Proxy's request or a guardrail's own LLM call, chooses its
entry's key when it starts, not when its response is built, with
:func:`~smarter.apps.core.journal.context.journal_context`. Every token charge that the request makes, to the LLMClient or
Proxy, its Provider, the user, their account and their API key, carries the same key, as its ``journal_key``. The two
records complete each other: the charges hold the tokens and their cost; the entry holds when, by whom, with which
key, and how the request ended. That is all that the usage reports of
:doc:`Providers </smarter-resources/provider/reports>` and
:doc:`Proxies </smarter-resources/proxy/reports>` read: nothing else is recorded for them. Turning the journal off
therefore also turns off their breakdowns by user, account, API key and source, and leaves only a superuser's
totals, from the hourly aggregated charges.

The ``request`` document records what the request asked for, but never how it
was authenticated. ``META`` keeps only an allowlist of headers, such as the
host, user agent, referer and forwarded address, so the ``Authorization``
header, which carries an API key, and the session and CSRF cookies are never
stored. The ``body`` is the request's body, parsed: the JSON of a prompt,
including its ``messages``, or the YAML manifest that ``apply`` sends. Every
value whose key names a credential, such as ``password``, ``apiKey`` or
``session_key``, is replaced with ``********``, and so is a ``Secret``
manifest's ``spec.config.value``. A binary body, or one larger than 1 MB, is
recorded as its size only. See
:class:`~smarter.lib.django.http.serializers.HttpAnonymousRequestSerializer`.

In the Django admin console, a journal entry's page shows the prompt and the
LLM's reply of a chat completion, the last ``user`` message of the request's
``body`` and the first choice of the response, above the two documents.

Responses
---------

Every journaled response is a JSON object with the same envelope. Smarter adds
two keys to whatever data the view returns: ``api``, the API version, and
``metadata``, which names the command and the resource kind. When the journal
is enabled, ``metadata`` also carries the entry's ``key``:

.. code-block:: json

   {
     "data": {
       "...": "the view's own response data"
     },
     "api": "smarter.sh/v1",
     "metadata": {
       "command": "apply",
       "thing": "Guardrail",
       "key": "0d4c2f1e...  (64 characters)"
     }
   }

The key ties a client's response to its permanent record. A client can keep it,
or quote it in a support request, and an administrator can look up exactly that
entry later. If a view returns something other than an object,
the envelope wraps it: a string becomes ``{"response": "..."}``. A list is
journaled but returned as is, without the envelope or a key.

Error responses use the same envelope, with an ``error`` object in place of the
view's data:

.. code-block:: json

   {
     "error": {
       "errorClass": "SAMBrokerNotFoundError",
       "stacktrace": "Traceback (most recent call last): ...",
       "description": "Guardrail my-guardrail not found",
       "status": 404,
       "args": "url=https://api.example.com/api/v1/cli/describe/Guardrail/",
       "cause": "Python Exception",
       "context": "thing=Guardrail, command=describe",
       "thing": "Guardrail",
       "command": "describe"
     },
     "api": "smarter.sh/v1",
     "metadata": {
       "command": "describe",
       "thing": "Guardrail",
       "key": "..."
     }
   }

The envelope, the ``error`` object and a journal entry are Pydantic models,
the journal's API contract, in :mod:`smarter.apps.core.journal.contract.models`.
Responses are built from those models, and their JSON Schema is committed as
``smarter/apps/core/journal/contract/journal-contract.schema.json``, which
``manage.py export_journal_contract_schema`` regenerates. The keys of the
``error`` object are also listed in
:class:`~smarter.apps.core.journal.enum.SmarterJournalApiResponseErrorKeys`. How
exceptions map to status codes is described in :doc:`error-handling`.

Journaling Never Breaks a Request
---------------------------------

smarter-api chooses the entry's key and returns it in ``metadata.key``. Then it
sends the Celery task ``create_journal_entry`` to Redis with the request and the
response, and smarter-worker inserts the ``SAMJournal`` row. When Redis is down,
smarter-api inserts the entry itself, so a failure costs speed, never an entry.

The journal can't make a response fail. If the entry can be neither queued nor
saved, for example because a value can't be serialized, Smarter sends the
``journal_entry_failed`` signal, whose receiver logs the error, with the user,
resource kind, command and status, and returns the response without a ``key``.
A response with the journal enabled but no ``key`` in its metadata is the sign
that an entry is missing. Monitor the application logs for ``could not create
journal entry`` if your compliance requirements need every request to be
recorded.

Reading the Journal
-------------------

The journal is an audit record for administrators, not data for applications.
Only superusers can read it, in one of three ways.

**The Django admin console.** Staff users read it under **Smarter Journal**,
where entries are listed newest first with their date, user, resource kind,
command and status code, and can be sorted by those columns. Each entry opens
to show its full request and response documents.

**The journal API.** Superusers can read it at ``/api/v1/journal/``, with a
web console session or an API key:

- ``GET /api/v1/journal/`` returns one page of entries, newest first, without
  their request and response documents. The optional query parameters
  ``page``, ``page_size`` (up to 100), ``search`` (matches an entry's key,
  resource kind or command) and ``ordering`` (``createdAt``, ``user``,
  ``thing``, ``command`` or ``statusCode``, with a leading ``-`` for
  descending order) are those of every Smarter list API.
- ``GET /api/v1/journal/<key>/`` returns one entry, with its request and
  response documents.

Both also accept ``POST``. A user who isn't a superuser is refused. Each read
sends a signal, ``journal_entry_accessed`` or ``journal_entries_listed``, so
that reads of the journal can themselves be audited.

.. code-block:: json

   {
     "objects": [
       {
         "key": "0d4c2f1e...  (64 characters)",
         "createdAt": "2026-10-11T22:46:00.123456Z",
         "user": "admin",
         "thing": "Guardrail",
         "command": "apply",
         "statusCode": 200
       }
     ],
     "pagination": {"page": 1, "pageSize": 25, "numPages": 1, "count": 1, "search": "", "ordering": "",
                    "sortFields": ["command", "createdAt", "statusCode", "thing", "user"]}
   }

**The database.** Because entries are ordinary database rows, they can also be
queried directly for an audit, by ``key``, by ``user``, by ``resource_locator``,
by ``api_key_locator`` or by a ``created_at`` range, which are the fields the
table indexes.

Storage and Retention
---------------------

Journal entries are written to the ``SAMJournal`` table of the platform
database, one row per entry, which holds each entry's fields and the JSON of its
request and response. With the journal enabled, it is usually the
fastest-growing table in a Smarter installation. Plan for its growth before you enable it in
production:

- **Estimate the volume.** Multiply the number of API calls per day,
  especially prompts, by the size of a typical request and response. Then
  multiply by your retention period.
- **Set the retention.** An entry is kept for
  ``SMARTER_PLATFORM_JOURNAL_RETENTION_MONTHS`` months, 12 by default. Celery
  Beat runs ``prune_journal_entries`` every day, which deletes the entries
  older than that, and the token charges that carry their keys, since the usage
  reports join the two and neither is useful without the other. See
  :doc:`/smarter-platform/configuration`.
- **Archive by date.** Entries are never updated, and the platform reads them
  only for its usage reports, so entries that must outlive the retention can be
  exported before it ends, for example to compressed JSON files in object
  storage with a retention lock.
- **Turn it off where it isn't needed.** Development and test installations
  rarely need a journal. Leave ``enable_journal`` off there.

Security Considerations
-----------------------

The journal is a complete record, and it should be protected like one.

- **It holds no credentials it can recognize.** The ``request`` document never
  holds the ``Authorization`` header or the session and CSRF cookies, and the
  body's credentials are masked by their key names. A credential under a key
  that doesn't name one, or inside free text such as a prompt, is stored as it
  was sent. Restrict who can read the journal and its archives, and encrypt
  them at rest. This is why the journal API is limited to superusers, and why
  its list never includes the documents.
- **It contains user content.** Prompt responses and completions can hold
  personal or confidential information. Your privacy obligations, such as
  data-subject access and deletion requests, apply to the journal and its
  archives too.
- **Smarter does not enforce immutability.** Smarter never changes an entry,
  and deletes it only when its retention ends, but the database does not stop others from doing so. Staff users can change
  and delete entries in the Django admin console, and deleting a user also
  deletes that user's journal entries. If your rules require a tamper-proof
  record, archive entries promptly to storage that enforces write-once
  retention.

Technical Reference
-------------------

- :doc:`../developer-reference/smarter-journal`: the journal's enumerations,
  model, response classes, API contract, serializers, API views and signals.
- :doc:`../../smarter-platform/system-administration/costs-and-auditing/smarter-journal`: enabling the journal, and how
  it differs from Django and application logs.
- :doc:`error-handling`: how CLI views turn exceptions into journaled error
  responses.
