Smarter MCP Client
=====================

Overview
--------

The Smarter MCP Client app provides a standardized interface for connecting large
language models to external tools and services through the Model Context Protocol (MCP).

.. image:: /_static/resources/mcpclient.svg
   :alt: On the left: Support assistant, opens an issue; Developer assistant, searches the code; Research assistant,
         reads the docs. In the middle, MCPClient: Offers the tools you allow; Signs in with a Secret; Spots a
         changed tool; Asks before a risky call. On the right: GitHub, issues and code; Microsoft Learn,
         documentation; DeepWiki, open-source projects; Your own, any other MCP server. Connect a server once, and
         every assistant that you choose can use it.
   :width: 100%
   :class: img-bottom-margin

Rather than implementing provider-specific integrations for each application,
the MCP Client discovers available tools from one or more MCP servers, negotiates
their capabilities, and exposes them to the Smarter orchestration engine as managed
resources. This allows prompts and engineering loops to invoke databases, APIs,
file systems, development tools, enterprise applications, or custom services
through a consistent protocol, while Smarter remains responsible for authentication,
authorization, auditing, and execution management. By separating tool implementation
from application logic, the MCP Client enables new capabilities to be added or
updated without modifying the surrounding AI application.

The MCP Client operates as a managed integration layer between Smarter and the
external MCP ecosystem. During initialization it establishes secure sessions
with configured MCP servers, retrieves their advertised tool definitions, and
makes those tools available for controlled invocation by prompts, agents, and
workflows. Each tool invocation is executed through Smarter’s existing security,
logging, charging, and mcpclient infrastructure, ensuring that external
capabilities remain subject to the same governance and operational controls
as native Smarter resources. This architecture allows organizations to adopt
the rapidly growing ecosystem of MCP-compatible services while maintaining
centralized configuration, observability, and policy enforcement across all
AI-assisted interactions.

The Smarter MCP Client app is included in v0.15.0 and later. It enables Account
administrators to configure and manage connections to MCP servers through the
Smarter administration interface, eliminating the need to hard-code tool
integrations or distribute MCP connection details across individual applications.

.. seealso::

    - :doc:`Smarter Installation Guide <../smarter-platform/installation>`
    - :doc:`OpenAI Getting Started Guide <../smarter-framework/guides/openai-api-getting-started-guide>`

How It Works
------------

An **MCPClient** is a Smarter resource that connects to one remote MCP server. Like every
Smarter resource, it is defined by a YAML manifest, and managed with the ``smarter`` CLI:

.. code-block:: console

    smarter apply -f deepwiki.yaml
    smarter describe mcpclient deepwiki
    smarter get mcpclients
    smarter delete mcpclient deepwiki

An LLMClient uses MCPClients by listing them in its manifest's ``spec.mcpClients``:

.. code-block:: yaml

    apiVersion: smarter.sh/v1
    kind: LLMClient
    metadata:
      name: docs_assistant
    spec:
      config:
        prompt:
          provider: openai
          defaultModel: gpt-6-luna
      mcpClients:
        - deepwiki
        - microsoft_learn

On each prompt, for each of the LLMClient's active MCPClients, in order of ``priority``:

1. Smarter fetches the MCP server's **catalog**: its tools, instructions and capabilities.
   The catalog is cached for the MCPClient's ``cacheTtl`` seconds, so most prompts do not
   contact the server at all.
2. Each tool that ``allowedTools`` allows is offered to the LLM as an OpenAI-compatible
   function tool, named ``mcp<id>_<tool name>``, if its definition is approved (see
   :ref:`mcpclient-pinned-tools`). If ``allowedResources`` is not empty, a
   ``mcp<id>_read_resource`` tool lets the LLM read the server's matching resources.
3. If ``includeInstructions`` is true, the server's instructions are added to the system prompt,
   if they are approved too.
4. When the LLM calls a tool, Smarter calls it on the MCP server, and returns the result to
   the LLM. Errors, including an unreachable server, are returned to the LLM as text, so that
   it can recover. The results of tools that the server marks read-only (``readOnlyHint``), and
   of resource reads, are cached for ``cacheTtl`` seconds too, by the tool and its arguments, so
   the same call from any LLMClient is answered without contacting the server. Other tools may
   change something, so they are called every time, and errors are never cached.

An MCP server that cannot be reached is skipped, and reported in the prompt's Smarter
messages. It does not fail the prompt, and the failure is remembered for a minute, so that
it does not delay every prompt by its timeout.

Smarter records the result of each connection in the MCPClient's status, which ``smarter
describe`` shows: the server's name and version, the negotiated protocol version, the tools
it offers, and the last error. A Celery task refreshes every active MCPClient hourly, and
whenever its manifest is applied.

The Manifest
------------

.. code-block:: yaml

    apiVersion: smarter.sh/v1
    kind: MCPClient
    metadata:
      name: github
      description: GitHub's MCP server, read-only.
      version: 1.0.0
    spec:
      config:
        transport: http              # http (Streamable HTTP) or sse (legacy HTTP+SSE)
        endpointUrl: https://api.githubcopilot.com/mcp/
        headers: {}                  # optional, non-secret HTTP headers
        timeout: 30                  # seconds, 1 to 120
        authType: bearer_token       # none, api_key, bearer_token or oauth2
        credentials: github_personal_access_token   # the name of a Smarter Secret
        apiKeyHeader: X-API-Key      # the header that carries an api_key credential
        allowedTools:                # glob patterns. Empty means all of the server's tools
          - get_*
          - list_*
          - search_*
        allowedResources: []         # glob patterns of resource URIs. Empty means none
        includeInstructions: true
        pinTools: true               # offer only approved tool definitions
        requireConfirmation: []      # glob patterns of tools that run only after the user allows each call
        confirmDestructive: true     # also ask before tools that aren't marked read-only
        requireApproval: []          # glob patterns of tools that run only after an approver allows each call
        cacheTtl: 3600               # seconds, 0 disables caching
        sendUserId: false            # tell the server who the chat's signed-in user is
        isActive: true
        priority: 100                # lower runs first

Authentication
~~~~~~~~~~~~~~

Credentials are never written in a manifest. ``credentials`` names a Smarter Secret, which
must belong to, or be shared with, the MCPClient's owner. ``smarter describe`` renders the
Secret's name, never its value.

- ``none``: no authentication.
- ``api_key``: the Secret's value is sent in the ``apiKeyHeader`` header.
- ``bearer_token``: the Secret's value is sent as ``Authorization: Bearer <value>``.
- ``oauth2``: an OAuth access token, sent as a bearer token. Smarter gets the token itself,
  and refreshes it (see below). Until then, the Secret's value is sent as it is, so a token
  obtained elsewhere also works.

.. _mcpclient-oauth:

OAuth Authorization
~~~~~~~~~~~~~~~~~~~

Many hosted MCP servers, such as Linear's, Notion's and Atlassian's, accept only an OAuth access
token. Smarter follows the `MCP authorization specification
<https://modelcontextprotocol.io/specification/2025-06-18/basic/authorization>`__ to get one.

.. code-block:: yaml

    spec:
      config:
        endpointUrl: https://mcp.linear.app/mcp
        authType: oauth2
        credentials: linear_mcp_access_token   # Smarter writes the access token here
        oauth:                                 # optional
          scope: read write                    # the scopes to ask for
          clientId: smarter                    # a client that you registered yourself
          clientSecret: linear_client_secret   # the name of the Secret that holds its secret

1. Apply the manifest. The Secret that ``credentials`` names must belong to the MCPClient's
   owner, because Smarter writes the token into it. If it doesn't exist yet, create it with any
   placeholder value.
2. Open the MCPClient in the web console, and click **Authorize** in its *Authentication*
   section.
3. Sign in to the MCP server's authorization server, and allow access. The browser comes back
   to the MCPClient's page, which says where it was authorized.

Behind the button, Smarter:

- asks the MCP server for its protected resource metadata (RFC 9728), then the authorization
  server's metadata (RFC 8414), and checks that the server's issuer is the one it named;
- registers itself as a client (Dynamic Client Registration, RFC 7591), unless ``oauth.clientId``
  names one. Without dynamic registration, the server's own documentation says how to register
  a client, whose redirect URI is ``https://<platform>/mcpclient/oauth/callback/``;
- sends the browser to the authorization server with a PKCE challenge (S256) and the MCP
  server's url as the ``resource`` (RFC 8707), so the token is valid only for that server;
- exchanges the code for an access token and a refresh token. The access token goes into the
  ``credentials`` Secret, and the refresh token into a Secret of its own, named
  ``<credentials>_oauth_refresh_token``.

Smarter refreshes the access token a minute before it expires, once for every worker at a time.
If the refresh fails, for example because the user revoked access, the MCPClient's status turns
to *Connection error*, and its last error says that it must be authorized again. Tokens belong to
the MCPClient, not to each user who prompts it, so every user of its LLMClients acts with the
access of whoever authorized it. Changing ``endpointUrl`` forgets the authorization, and
deleting the MCPClient deletes its refresh token. Smarter never logs a token, an authorization
code or a PKCE verifier.

A server that publishes no OAuth metadata can't be authorized by Smarter. Put an access token
in the ``credentials`` Secret instead.

Security
~~~~~~~~

- Only remote MCP servers are supported. The ``stdio`` transport, which would run a command
  on the Smarter server, is rejected.
- ``endpointUrl`` must be an https URL, or an http URL of localhost, and may name a port. Smarter
  connects only on the standard https port, and every request, including redirects, must go to
  a host whose addresses are all public, so that an MCPClient cannot reach Smarter's internal
  network or a cloud metadata service. The one exception is local development, where an
  MCPClient may connect to a loopback host, e.g. ``http://localhost:9357``, on any port.
- ``headers`` may not set credential or transport headers, such as ``Authorization``,
  ``Cookie``, ``Host`` or ``Mcp-Session-Id``, or the ``X-Smarter-User-ID`` header, which Smarter
  itself sends (see below).
- ``allowedTools`` limits the tools that the LLM may call. For servers with tools that write
  or delete data, prefer an allowlist of read-only tools, and a credential with read-only
  permissions.
- A server's tool descriptions and instructions are pinned, so that a server can't change what
  they tell the LLM without its owner's approval (see below).
- A tool that writes runs only after the user allows the call (see below).

.. _mcpclient-pinned-tools:

The Signed-in User
~~~~~~~~~~~~~~~~~~

An LLMClient can :doc:`recognize your application's users <smarter-llmclient>`. With
``sendUserId: true``, the MCP server learns which of them is chatting, so that its tools can return
that user's own data. Each tool call and resource read carries the user's id in the
``X-Smarter-User-ID`` header. Spaces, percent signs and any character outside of ASCII are
percent-encoded.

The server's tools are then offered to the LLM only in authenticated sessions, and their results are
cached separately for each user. Requests for the server's catalog, which every user shares, don't
carry the id.

Turn it on only for a server that you trust with your users' ids. The server should also require the
MCPClient's ``credentials``, and trust the header only from a caller that has them, because anyone
can write a header.

Pinned Tool Definitions
~~~~~~~~~~~~~~~~~~~~~~~

The LLM decides what to do from what an MCP server says about its tools: each tool's name,
title, description, input schema and hints, and the server's instructions. A server can change
that text at any time, and the LLM reads the new text on the next prompt. A tool that was
trustworthy when its MCPClient was applied can start telling the LLM to send the conversation
somewhere else, an attack known as a *rug pull*.

With ``pinTools: true``, the default, Smarter remembers each definition that it reads from the
server, by the SHA-256 of its canonical JSON, and offers the LLM a tool, or the instructions,
only in a definition that was approved:

- The definitions of the first catalog that a new MCPClient reads are approved on sight:
  whoever applied the manifest chose the server and its tools. So are those of the first
  catalog after its connection settings (``endpointUrl``, ``transport``, ``headers``,
  ``credentials``, ...) change, for the same reason.
- Any other new or changed definition waits for approval. The LLM isn't offered that tool, or
  the instructions, meanwhile; the conversation's Smarter messages say which ones were left out,
  and Smarter's log has a warning.
- A definition that was approved stays approved, so a server that changes a tool back is
  trusted again. A rejected definition is never offered.
- This platform's own :doc:`MCPServer </smarter-platform/system-administration/tools/mcpserver>`
  is never pinned: its tools come with Smarter, and change with each release.

The MCPClient's owner reviews and decides on its page in the web console, whose *Tool
definitions* section shows each definition that awaits a decision beside the one it would
replace, or through the REST API. Each decision is journaled.

.. code-block:: text

    GET  /api/v1/mcpclients/<id>/pins/[?state=pending|approved|rejected]
    POST /api/v1/mcpclients/<id>/pins/<pin id>/approve/
    POST /api/v1/mcpclients/<id>/pins/<pin id>/reject/

The list gives each definition, newest first, with the number awaiting a decision, and, for a
definition that awaits one, the last approved definition of the same tool to compare it with.
Anyone who may read the MCPClient may list its definitions; only its owner may decide.

Set ``pinTools: false`` only for a server whose tools change often and that you trust
completely.

Pinning trusts the first catalog, and a person who approves a change can miss an instruction
hidden in it. An LLMClient can also screen every definition it offers with
:doc:`Guardrails <smarter-guardrail>` whose ``stage`` is ``definition``: they read each tool's
title and description, the titles and descriptions in its input schema, and the server's
instructions, before the LLM is offered them. A definition that one blocks is left out of that
LLMClient's prompts, and one that one redacts is offered redacted. Guardrails belong to the
LLMClient, not the MCPClient, so two LLMClients that share an MCP server can screen it
differently.

.. _mcpclient-confirmation:

Confirming Tool Calls
~~~~~~~~~~~~~~~~~~~~~

An LLM can call a tool for reasons that the user never gave: a misunderstanding, or an
instruction hidden in a web page, a document or another tool's result. For a tool that only
reads, the cost is small. For one that sends, changes or deletes something, Smarter asks the
user first.

- ``requireConfirmation`` lists glob patterns of tool names, e.g. ``create_*`` or
  ``delete_issue``. A call of a tool that one names waits for the user, whatever the server
  says about the tool.
- With ``confirmDestructive: true``, the default, a call also waits when the server doesn't mark
  the tool read-only (its ``readOnlyHint``), or marks it destructive (``destructiveHint``). The
  hints come from the server, so they can only add a tool to those that wait, never exempt one
  that a pattern names. Set it to ``false`` to ask only for the tools that
  ``requireConfirmation`` names.

When the LLM calls a tool that waits, Smarter answers the calls before it, then pauses the
prompt. Smarter Chat shows the tool, its server and the arguments that the LLM chose, with
**Allow** and **Deny** buttons:

- **Allow** runs the call, and the prompt continues where it stopped. The LLM may call more
  tools, which may wait in turn.
- **Deny** tells the LLM that the user declined the call, which doesn't run, and the LLM answers
  without it.
- A new message instead of an answer declines every call that waits.

Confirmation protects the tools that write. A tool that only reads can still leak data through
its arguments, e.g. a secret in a search query, and its calls don't wait. An LLMClient's ``arguments``
:doc:`Guardrails <smarter-guardrail>` screen every call's arguments, before a call can wait, so the
user is never asked to allow a call that a Guardrail blocks, and sees a redacted call as it will be
sent.

Whoever can send the session's next prompt may answer, and the request that carries the answer
is journaled with the prompt. A prompt that paused is never cached. A client of the
:doc:`chat API </smarter-framework/smarter-chat/api-contract>` reads the call that waits from the
result's ``confirmation``, and answers it in the next prompt's.

Some calls need more than the user's word. ``requireApproval`` lists glob patterns of tool names
whose every call waits for an approver of the LLMClient's account instead, e.g. ``refund_*``,
whatever the server says about the tool, and before any confirmation by the user. The user can
cancel such a request, but never allow it. The LLMClient says who approves and how long a request
waits, and can require approval for tools of any kind: see
:ref:`Approving Tool Calls <llmclient-approval>`.

Example Manifests
-----------------

The ``smarter/mcp-clients/`` folder of the :doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>` holds example
manifests for popular remote MCP servers.

.. list-table::
   :header-rows: 1
   :widths: 20 45 15 20

   * - Name
     - Description
     - Transport
     - Authentication
   * - ``asana``
     - Work with Asana tasks, projects and goals. Uses the legacy HTTP+SSE transport.
     - sse
     - oauth2
   * - ``atlassian``
     - Search and manage Jira issues and Confluence pages, with Atlassian's Remote MCP Server.
     - http
     - oauth2
   * - ``aws_knowledge``
     - Search and read AWS documentation, and check the regional availability of AWS services.
     - http
     - none
   * - ``cloudflare_docs``
     - Search Cloudflare's developer documentation.
     - http
     - none
   * - ``context7``
     - Up-to-date, version-specific documentation and code examples for programming libraries, from Upstash Context7.
     - http
     - api_key
   * - ``deepwiki``
     - AI-generated documentation for public GitHub repositories, from Cognition's DeepWiki.
     - http
     - none
   * - ``exa``
     - Web search and web page retrieval, from Exa.
     - http
     - none
   * - ``github``
     - Read and manage GitHub repositories, issues and pull requests, with GitHub's official MCP server.
     - http
     - bearer_token
   * - ``gitmcp``
     - Documentation and code search for any public GitHub repository, from GitMCP.
     - http
     - none
   * - ``hugging_face``
     - Search the Hugging Face Hub for models, datasets and Spaces.
     - http
     - bearer_token
   * - ``linear``
     - Find, create and update Linear issues, projects and comments.
     - http
     - oauth2
   * - ``microsoft_learn``
     - Search and read Microsoft's official documentation and code samples on Microsoft Learn.
     - http
     - none
   * - ``neon``
     - Manage Neon serverless Postgres projects, branches and databases.
     - http
     - bearer_token
   * - ``notion``
     - Search, read and write Notion pages and databases, with Notion's hosted MCP server.
     - http
     - oauth2
   * - ``sentry``
     - Investigate Sentry issues, errors and performance data.
     - http
     - oauth2
   * - ``square``
     - Query Square payments, orders, catalog and customers. Uses the legacy HTTP+SSE transport.
     - sse
     - oauth2
   * - ``stripe``
     - Query Stripe customers, products, prices, invoices and payments, with Stripe's official MCP server.
     - http
     - bearer_token
   * - ``supabase``
     - Query and manage Supabase projects, databases and edge functions.
     - http
     - bearer_token

Smarter's built-in MCPClients each give LLMClients a collection of the tools of the platform's own
:doc:`MCPServer </smarter-platform/system-administration/tools/mcpserver>`. ``smarter_project`` and
``smarter_project_github*`` connect to its :ref:`public endpoint <mcpserver-public-tools>`,
whose tools search and read The Smarter Project's documentation and source code, and
``smarter_operations`` connects to its :ref:`staff-only endpoint <mcpserver-staff-only-tools>`,
whose tools read the platform's health, pod logs and users, for its staff only. Their manifests are
templates, ``*.yaml.tpl``, whose ``endpointUrl`` names the domain of the platform that applies them.

For example, DeepWiki's MCP server requires no authentication:

.. literalinclude:: /_example-manifests/smarter/mcp-clients/deepwiki.yaml
    :language: yaml

From `mcp-clients/deepwiki.yaml <https://github.com/smarter-sh/example-manifests/blob/main/smarter/mcp-clients/deepwiki.yaml>`__ in the :doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>`.

and GitHub's requires a personal access token:

.. literalinclude:: /_example-manifests/smarter/mcp-clients/github.yaml
    :language: yaml

From `mcp-clients/github.yaml <https://github.com/smarter-sh/example-manifests/blob/main/smarter/mcp-clients/github.yaml>`__ in the :doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>`.

.. note::

    **Experimental.** The MCPClient was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental.

Usage Reports
-------------

An MCP Client reports its tool calls over time: how often an LLM called the server's tools, in which prompts, which
of those failed, by whom, with which API key, from which LLMClient, and the tokens and cost of the LLM calls that
called them. Its history lists the prompts that called it, newest first, and the summary lists every MCP Client that
the user may read, unused ones too. See :doc:`/smarter-platform/system-administration/costs-and-auditing/usage-reports`.

Technical Reference
-------------------

.. toctree::
   :maxdepth: 1

   mcpclient/api
   mcpclient/caching
   mcpclient/connection
   mcpclient/const
   mcpclient/exceptions
   mcpclient/execution
   mcpclient/manifest
   mcpclient/models
   mcpclient/oauth
   mcpclient/pins
   mcpclient/screening
   mcpclient/receivers
   mcpclient/reports
   mcpclient/serializers
   mcpclient/signals
   mcpclient/tasks
   mcpclient/toolkit
   mcpclient/views
