Smarter AI Resource Reference
==============================

Smarter is a governed platform for building LLM-powered applications. Every capability in Smarter —
from calling a model, to running a tool, to storing a credential — is expressed as a declarative
**Resource**. You describe your application's Resources, and everything around them is already there, down to
the :doc:`reports <smarter-platform/system-administration/costs-and-auditing/usage-reports>`.

.. image:: _static/smarter-resources.svg
   :alt: A small block, your application, described in a conversation with App Builder or in a few YAML manifests,
         stands on a much larger one: what Smarter provides for every application. One Proxy for all of your
         organization's AI (Proxy, Provider); budgets that stop spending at the limit (Budget); a complete audit
         trail of prompts, answers and costs (Prompt); guardrails on prompts, tools and answers (Guardrail);
         security at every layer (Secret, SmarterAuthToken); your organization chart, each part with its own access
         (Account, User); your databases, APIs and documents (SqlPlugin, ApiPlugin, Vectorstore); a chat window, web
         address and certificate (LLMClient, CustomDomain); and capacity that scales with demand (LLMHost,
         LLMHostCompute). Below them, reports on all of it: who uses what, how much, and what it costs.
   :width: 100%
   :class: img-bottom-margin

What sets Smarter apart is how those Resources are created: entirely through a
:doc:`Smarter Application Manifest (SAM) <smarter-framework/smarter-manifests>`, a plain
`YAML <https://en.wikipedia.org/wiki/YAML>`__ file that declares a Resource's desired state. There
is no separate SDK to learn and no resource-specific API call to make — an Account, a Secret, an
LLMClient, an Orchestrator, a Plugin, all of it is created and managed the same way, by applying a
manifest. No other platform offers this: the entire surface area of the system, from infrastructure
concerns like credentials and self-hosted models down to individual conversational guardrails, is
addressable through one declarative interface. Because SAM files are versioned, diffed, and reviewed
like any other infrastructure-as-code, and because they're plain, human-readable YAML, they can be
understood and applied by non-developers using the web console.

.. code-block:: yaml
   :caption: Example Manifest

   apiVersion: smarter.sh/v1
   kind: Secret
   metadata:
     description: |
       The password of stackademy_catalog, the read-only user of Stackademy's course database, stackademy. It is a
       public password of a demonstration database, which anyone may read: never use it for anything else.
       See the annotations below for the connection details.
     name: stackademy_catalog_db_password
     version: 2.0.0
     tags:
       - example
       - stackademy
     annotations:
       smarter.sh/stackademy/host: smarter-mariadb
       smarter.sh/stackademy/port: "3306"
       smarter.sh/stackademy/db: stackademy
       smarter.sh/stackademy/user: stackademy_catalog
       smarter.sh/stackademy/access: anyone may read the course catalogue
   spec:
     config:
       value: stackademy_catalog

From `src/frontoffice/secrets/stackademy-catalog-db-password.yaml <https://github.com/smarter-sh/stackademy/blob/main/src/frontoffice/secrets/stackademy-catalog-db-password.yaml>`__ in the :doc:`Stackademy example project </smarter-framework/smarter-manifests/stackademy>`.

Smarter manifest files can be processed by the :doc:`Smarter CLI <smarter-framework/smarter-cli>` as well as by
drag-and-drop on the web console, both of which interact seamlessly and securely
with the :doc:`Smarter API <smarter-framework/smarter-api>` to provision, update, and manage the lifecycle of Smarter Resources.
The Smarter Project maintains a :doc:`VS Code Extension <smarter-framework/vs-code-extension>` that validates
SAM files as you write them, completes and documents their keys, and applies them to your platform.

Resources compose into four layers, and understanding those layers is the fastest way to understand
the platform:

**Access & Governance**
   :doc:`smarter-resources/smarter-account` and :doc:`smarter-resources/smarter-secret` establish who
   is acting, what they're permitted to access and spend, and how credentials are stored and retrieved without
   ever appearing in plaintext. :doc:`smarter-resources/smarter-budget` caps what any user, account, or
   resource may spend, and :doc:`smarter-resources/smarter-proxy` gives governed access to a provider's own
   API without handing out its key. Every other resource operates within the boundaries these set.

**Model Connectivity**
   :doc:`smarter-resources/smarter-provider` and :doc:`smarter-resources/smarter-llmhost` are the two
   ways a model reaches Smarter — a third-party API such as OpenAI or Anthropic, or a self-hosted,
   freely downloadable model you run and manage yourself. :doc:`smarter-resources/smarter-llmclient`
   sits in front of both, giving prompts and applications one consistent interface regardless of which
   kind of model is actually answering the request, and :doc:`smarter-resources/smarter-custom-domain`
   serves LLMClients from your own branded domain. :doc:`smarter-resources/smarter-orchestrator` sits
   in front of LLMClient in turn, coordinating a collection of LLMClients — as Harnesses, each with its
   own role — toward a single agentic objective, using a configurable strategy such as sequential
   hand-off, parallel fan-out, supervisor/worker delegation, routing, or voting/debate.

**Extensibility & Trust**
   :doc:`smarter-resources/smarter-llmtool` is how a model does things beyond generating text — Static,
   Skill, API, and SQL tool calls — reaching external systems through
   :doc:`smarter-resources/smarter-connection` and the wider Model Context Protocol ecosystem through
   :doc:`smarter-resources/smarter-mcpclient`. :doc:`smarter-resources/smarter-vectorstore` gives those
   plugins and prompts a self-hosted knowledge base to retrieve from. None of this is unsupervised:
   :doc:`smarter-resources/smarter-guardrail` inspects every request and response, enforcing moderation
   and security policy regardless of which model, plugin, or data source is involved.

**Conversation**
   :doc:`smarter-resources/smarter-prompt` is where it all lands — a chat conversation with archivable
   history, capturing what was asked, what tools ran, what the guardrails did, and what came back.

This layered design is what makes Smarter auditable end to end: an administrator can trace any single
:doc:`smarter-resources/smarter-prompt` back through the guardrail checks, tool calls, and model
connection that produced it, and back further still to the account and budget that authorized it in
the first place. Where a prompt was produced as one step of a multi-agent workflow, that trail extends
one layer further still, to the :doc:`smarter-resources/smarter-orchestrator` run and the sequence of
Harness invocations that led to it.

Because Resources are layered rather than monolithic, different roles on a team naturally gravitate
toward different parts of the stack, without needing to understand the whole thing to be productive:

- **Prompt engineers** work in the Conversation and Extensibility layers — :doc:`smarter-resources/smarter-prompt`, :doc:`smarter-resources/smarter-llmtool`, and :doc:`smarter-resources/smarter-guardrail` — using :doc:`YAML manifests <smarter-framework/smarter-manifests>` and the :doc:`Smarter CLI <smarter-framework/smarter-cli>`.
- **Business Process Analysts** work downstream of the Conversation layer, querying archived :doc:`smarter-resources/smarter-prompt` history and :doc:`smarter-resources/smarter-account` usage data through Smarter's MariaDB database and reporting tools.
- **Application developers** work in the Model Connectivity and Extensibility layers, composing multi-agent workflows with :doc:`smarter-resources/smarter-orchestrator` and wiring :doc:`smarter-resources/smarter-connection` and :doc:`smarter-resources/smarter-mcpclient` resources into applications using Python, the :doc:`Smarter Application Framework <smarter-framework>`, and its built-in :doc:`REST APIs <smarter-framework/smarter-api>`.
- **Data scientists** work in the Model Connectivity layer, deploying and evaluating models and retrieval pipelines through :doc:`smarter-resources/smarter-llmhost` and :doc:`smarter-resources/smarter-vectorstore`.
- **DevOps engineers** work in the Access & Governance layer, provisioning :doc:`smarter-resources/smarter-secret` and :doc:`smarter-resources/smarter-llmhost` infrastructure through the :doc:`Smarter CLI <smarter-platform/system-administration/tools/cli>`, :doc:`GitHub Actions <smarter-framework/developer-reference/devops/ci-cd>`, and `Kubernetes <https://artifacthub.io/packages/helm/project-smarter/smarter>`_.
- **Cloud engineers** work alongside DevOps in Access & Governance and Model Connectivity, using Smarter's :doc:`infrastructure services <smarter-framework/technologies/infrastructure>`, on :doc:`AWS <smarter-framework/technologies/aws>` and :doc:`Kubernetes <smarter-framework/technologies/kubernetes>`, to scale self-hosted infrastructure.

.. toctree::
   :hidden:
   :maxdepth: 1

   smarter-frontoffice
   smarter-backoffice
   smarter-core

Every Kind of Resource
----------------------

Each kind has a page with its purpose, an example manifest and its technical reference. In the sidebar, the pages are in the
same three groups as Smarter's source code.

:doc:`Front Office <smarter-frontoffice>`
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. list-table::
   :widths: 25 75

   * - :doc:`LLMClient <smarter-resources/smarter-llmclient>`
     - An AI application that people talk to
   * - :doc:`Interview <smarter-resources/smarter-interview>`
     - A conversation that follows a fixed set of questions
   * - :doc:`Catalog <smarter-resources/smarter-catalog>`
     - What a business sells, for taking orders


:doc:`Back Office <smarter-backoffice>`
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. list-table::
   :widths: 25 75

   * - :doc:`Connection <smarter-resources/smarter-connection>`
     - Access to a database or an API
   * - :doc:`Database <smarter-resources/smarter-database>`
     - Tables that an application keeps for itself
   * - :doc:`FileStore <smarter-resources/smarter-file-store>`
     - Files that an application keeps for itself
   * - :doc:`Guardrail <smarter-resources/smarter-guardrail>`
     - A rule for what goes to a model and what comes back
   * - :doc:`LLMHost <smarter-resources/smarter-llmhost>`
     - A model that you run yourself
   * - :doc:`MCPClient <smarter-resources/smarter-mcpclient>`
     - The tools of an MCP server
   * - :doc:`Orchestrator <smarter-resources/smarter-orchestrator>`
     - Several LLMClients that work on one objective
   * - :doc:`LLMTool <smarter-resources/smarter-llmtool>`
     - The tools that a model can call: ``Plugin``, ``SqlPlugin``, ``ApiPlugin``, ``SkillPlugin``, ``WebsearchPlugin``,
       ``ImageSearchPlugin`` and ``FileLibraryPlugin``
   * - :doc:`Prompt <smarter-resources/smarter-prompt>`
     - A conversation and its history
   * - :doc:`Provider <smarter-resources/smarter-provider>`
     - A company's LLM API
   * - :doc:`Proxy <smarter-resources/smarter-proxy>`
     - Governed access to a provider's own API
   * - :doc:`Vectorsearch <smarter-resources/smarter-vectorsearch>`
     - A search of a Vectorstore, as a tool
   * - :doc:`Vectorstore <smarter-resources/smarter-vectorstore>`
     - Documents that can be searched by meaning


:doc:`Core <smarter-core>`
~~~~~~~~~~~~~~~~~~~~~~~~~~

.. list-table::
   :widths: 25 75

   * - :doc:`Account and User <smarter-resources/smarter-account>`
     - Who uses the platform, and what they own
   * - :doc:`Authtoken <smarter-resources/smarter-authtoken>`
     - An API key
   * - :doc:`Budget <smarter-resources/smarter-budget>`
     - A limit on spending
   * - :doc:`Custom Domain <smarter-resources/smarter-custom-domain>`
     - Your own domain, for your LLMClients
   * - :doc:`Secret <smarter-resources/smarter-secret>`
     - A credential, stored encrypted
