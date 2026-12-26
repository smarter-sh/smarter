.. Smarter documentation master file, created by
   sphinx-quickstart on 2025-Nov-24.

The Smarter Project |smarter-version|
=====================================

The Smarter Project is a free, open-source platform for governing the AI that your organization already uses, and for
building your own AI applications. An LLM is easy to call. The work lies in everything around it: deciding who may use
it, what it may spend, which data it can reach and what it must never say, and keeping a record that will answer an
auditor's questions years from now. Smarter does that work once, for every AI application you have, on infrastructure
that you control. There are two flagship products, both built on the same enterprise-ready foundation:

**Smarter Proxy Service, for the AI that you already have.** Your teams are probably using OpenAI, Anthropic, Google
Gemini and others today, each with its own account, its own keys and its own bill. The
:doc:`Proxy <smarter-resources/smarter-proxy>` brings all of them under one roof, with budgets that stop spending at the
limit, access control, guardrails on every prompt and answer, and reports of who uses what. It is easy to set up, because
your applications stay as they are: each one gets a new address and a new key.

**Smarter App Builder, for the AI that you aspire to build.** Tell :doc:`App Builder <smarter-framework/smarter-app-builder>`
about the problem in your own words, as you would tell a consultant. It asks about your users, your data and your limits,
recommends a design, and builds the application with you: one that can search the web, query your databases, call your
APIs, use MCP servers and hand work to other AI agents. You bring the knowledge of your field, and no code.

Beneath both is the same solid foundation. Everything in Smarter, from a
:doc:`chatbot <smarter-resources/smarter-llmclient>` to a :doc:`budget <smarter-resources/smarter-budget>` to a
:doc:`self-hosted LLM <smarter-resources/smarter-llmhost>`, is a :doc:`resource <smarter-resources>` described in a short,
readable :doc:`YAML manifest <smarter-framework/smarter-manifests>`. App Builder writes these files for you, an analyst
can read them, and an engineer can manage them with git. Whoever writes them, the same budgets,
:doc:`guardrails <smarter-resources/smarter-guardrail>` and :doc:`audit trail <smarter-platform/system-administration/costs-and-auditing/smarter-journal>` apply.

That also makes Smarter a complete **platform for teaching AI**. Students build working applications from the first hour,
on the same platform that they can use at work, with
:doc:`24 ready-to-teach courses <smarter-instructors/example-courses/index>` for corporate training, universities and
bootcamps.

New to Smarter?
---------------

- **From scratch:** :doc:`Why Smarter <smarter-overview>` | :doc:`Installation <smarter-platform/installation>` | `Smarter Hosting Options <https://blog.smarter.sh/2026/12/12/smarter-hosting-options/>`__
- **Control the AI you have:** :doc:`Smarter Proxy Service <smarter-resources/smarter-proxy>` | `Getting Started With Smarter Proxy Service <https://blog.smarter.sh/2026/12/09/getting-started-smarter-proxy/>`__
- **Build a new AI application:** :doc:`Smarter App Builder <smarter-framework/smarter-app-builder>`
- **Tutorial, Your First AI Application:** `Part 1: A chatbot in the workbench <https://blog.smarter.sh/2026/11/23/first-ai-application-part-1-workbench/>`__ | `Part 2: The YAML manifest <https://blog.smarter.sh/2026/11/23/first-ai-application-part-2-yaml-manifest/>`__ | `Part 3: Calling a REST API <https://blog.smarter.sh/2026/11/23/first-ai-application-part-3-rest-api/>`__ | `Part 4: Querying a SQL database <https://blog.smarter.sh/2026/11/23/first-ai-application-part-4-sql-database/>`__ | `Part 5: Guardrails <https://blog.smarter.sh/2026/11/23/first-ai-application-part-5-guardrails/>`__ | `Part 6: Searching documents with a Vectorstore <https://blog.smarter.sh/2026/11/23/first-ai-application-part-6-vectorstore/>`__ | `Part 7: Deploying and embedding a chatbot <https://blog.smarter.sh/2026/11/23/first-ai-application-part-7-deploy-embed/>`__ | `Part 8: Budgets and the Journal <https://blog.smarter.sh/2026/11/23/first-ai-application-part-8-budgets/>`__
- **Advanced tutorials:** `Build a Smarter Extension in Python <https://blog.smarter.sh/2026/11/01/smarter-extension-cookiecutter-how-to/>`__
- **More tutorials:** `Tutorials on the Smarter blog <https://blog.smarter.sh/category/tutorials/>`__ | :doc:`Video tutorials <external-links/youtube>`
- **Teaching AI:** :doc:`Instructor Guide <smarter-instructor>` | :doc:`Free Course Catalog <smarter-instructors/example-courses/index>`

Getting help
------------

Having trouble? We'd like to help.

- Try :doc:`Trouble Shooting <smarter-platform/trouble-shooting>`, which has answers to many
  common problems.
- Looking for specific information? Try the :ref:`genindex` or the :ref:`modindex`.
- Ask the community, or the @Smarter Developer bot, on :doc:`Slack <slack>`, or in
  `GitHub Discussions <https://github.com/smarter-sh/smarter/discussions>`__.
- Report bugs in Smarter in the `issue tracker <https://github.com/smarter-sh/smarter/issues>`__.

How the documentation is organized
----------------------------------

Smarter has a lot of documentation, organized by who it is written for. Knowing the parts will
help you find what you need:

- The :doc:`Platform Administration Guide <smarter-platform>` covers installing, configuring,
  securing and operating a Smarter platform, on a laptop or on Kubernetes.
- :doc:`Resources <smarter-resources>` has one page for each kind of resource that a manifest can
  declare, such as an LLMClient, a Plugin or a Guardrail: what it is for, a complete example
  manifest, and its technical reference.
- The pages of the resources are in three groups, as Smarter's own apps are. The :doc:`Front Office <smarter-frontoffice>` is what
  people use, starting with the LLMClient. The :doc:`Back Office <smarter-backoffice>` is the machinery behind it: models,
  tools, data and guardrails. The :doc:`Core <smarter-core>` is the foundation of both: users, accounts, permissions,
  budgets and the journal.
- The :doc:`Development Framework <smarter-framework>` is for programmers who build on Smarter: the API and CLI,
  OpenAPI, the SDKs, Smarter Chat, the integrations for WordPress, Drupal and other sites, and extensibility.
- :doc:`Developing Smarter <smarter-development>` is for contributors to Smarter itself: its architecture, the developer
  guides and the reference of its Python code.
- The :doc:`Instructor Guide <smarter-instructor>` and the
  :doc:`Free Course Catalog <smarter-instructors/example-courses/index>` are for trainers,
  teachers and the people who run a training program.
- Tutorials, which take you by the hand through building something, are published on
  `the Smarter blog <https://blog.smarter.sh/category/tutorials/>`__. Start with
  `Your First AI Application <https://blog.smarter.sh/2026/11/23/first-ai-application-part-1-workbench/>`__,
  which builds one application, a course advisor, part by part. The
  :doc:`case studies <case-studies/index>` follow real problems all the way to a working
  solution.

Teaching and training
---------------------

Smarter gives a training program a real platform to teach on, and a library of courses to teach
with, for every employee from non-programmers to platform engineers:

- **Courses:** :doc:`Free Course Catalog <smarter-instructors/example-courses/index>` | :doc:`Micro courses <smarter-instructors/example-courses/micro-courses>` | :doc:`Master classes <smarter-instructors/example-courses/master-classes>` | :doc:`Course formats <smarter-instructors/example-courses/micro-courses/course-formats>`
- **Running a class:** :doc:`Instructor Guide <smarter-instructor>` | :doc:`Accounts for cohorts <smarter-resources/smarter-account>` | :doc:`Budgets for learners <smarter-resources/smarter-budget>`
- **In practice:** :doc:`Case studies <case-studies/index>` | :ref:`AI training for your whole workforce <ai-training-courses>`

Contributing
------------

Learn how Smarter itself is developed, and how you can contribute:

- **Community:** :doc:`Contributing <smarter-framework/guides/contributing>` | :doc:`Code of conduct <smarter-framework/guides/code-of-conduct>` | :doc:`Contributors <contributors>` | :doc:`Slack <slack>` | :doc:`Support Smarter <external-links/support-smarter>`
- **How it's built:** :doc:`Developer guidelines <smarter-framework/guides/developer-guidelines>` | :doc:`Feature checklist <smarter-framework/guides/developer-feature-checklist>` | :doc:`Documentation <smarter-framework/guides/documentation>` | :doc:`Developing with Claude Code <smarter-framework/guides/claude-code>`
- **Design decisions:** :doc:`Architecture Decision Records <adr>` | :doc:`12-factor app <smarter-framework/guides/12-factor-app>`
- **Smarter over time:** :doc:`Semantic versioning <smarter-framework/guides/semantic-versioning>` | `Release notes <https://github.com/smarter-sh/smarter/blob/main/CHANGELOG.md>`__ | `Release announcements <https://blog.smarter.sh/>`__

.. toctree::
   :hidden:
   :maxdepth: 1
   :caption: Getting Started

   smarter-overview

.. toctree::
   :hidden:
   :maxdepth: 1
   :caption: Teaching and Training

   smarter-instructor
   smarter-instructors/example-courses/index
   case-studies/index

.. toctree::
   :hidden:
   :maxdepth: 1
   :caption: Community

   slack

.. toctree::
   :hidden:
   :maxdepth: 1
   :caption: Smarter Docs

   smarter-platform
   smarter-framework
   smarter-resources

.. toctree::
   :hidden:
   :maxdepth: 1
   :caption: External Resources

   external-links/support-smarter
   external-links/openapi
   external-links/manifest-reference
   external-links/json-schemas
   external-links/youtube
