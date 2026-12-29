.. Smarter documentation master file, created by
   sphinx-quickstart on 2025-Nov-24.

The Smarter Project |smarter-version|
=====================================

The Smarter Project is a free, open-source platform for securely running all of your organization's AI as one system, on
:doc:`infrastructure that you control <smarter-platform/installation>`. At its heart is the
:doc:`SAM architecture <smarter-framework/smarter-manifests>`. Everything in Smarter is a
:doc:`SAM Resource <smarter-resources>`, seamlessly integrated application components that you use
like building blocks, each declared with a
:doc:`Smarter Manifest <smarter-framework/smarter-manifests/example-manifests>`. Apply a manifest, and Smarter
immediately creates the resource, configures it, and integrates it to the other resources that it needs.
Change a manifest, and Smarter updates the resource automatically. You focus on the business problem,
and Smarter handles the plumbing. SAM Resources run the gamut from
:doc:`AI models <smarter-resources/smarter-provider>` and :doc:`Agents <smarter-resources/smarter-orchestrator>` to
:doc:`guardrails <smarter-resources/smarter-guardrail>`, :doc:`budgets <smarter-resources/smarter-budget>`,
:doc:`organizational policies <smarter-platform/system-administration/accounts-and-access>` and a plethora of integrations
to the :doc:`storage systems <smarter-resources/smarter-connection>` and
:doc:`apps <smarter-resources/smarter-mcpclient>` that your organization uses most.
Smarter is designed to be used by everyone in your organization, from analysts and product managers to platform engineers.

**Your applications are ready for production from the moment you create them.** Creating a working prototype is
often the easiest part of an AI
application. Most of the real effort goes into making it secure, scalable, well governed and useful to the business.
Some existing AI applications in your organizations might be wanting in some or all of these areas.
Smarter provides a solid foundation for every application:

- **Security.** Smarter provides end-to-end security. See the
  :doc:`security guide <smarter-platform/system-administration/security>`.
- **Scalability.** Smarter scales automatically with demand. See
  :doc:`operating at scale <smarter-platform/system-administration/operations/operating-at-scale>`.
- **Governance.** Smarter enforces your policies on every request. See
  :doc:`costs and auditing <smarter-platform/system-administration/costs-and-auditing>`.
- **Features.** Smarter provides out-of-the-box features that organizations demand of an AI application. See
  :doc:`resources <smarter-resources>`.
- **Visibility.** Smarter gives you built-in reports that show who uses your AI, how much, and what it costs. See
  :doc:`usage reports <smarter-platform/system-administration/costs-and-auditing/usage-reports>`.

Smarter's flagship products
----------------------------

**Smarter Proxy Service.** Gives you control of the AI that's already in your organization.
:doc:`Proxy Service <smarter-resources/smarter-proxy>` is easy to set up, and it immediately brings every existing AI project
under one secure roof, where you can see what each one does, who is behind it and what it costs, and control who has access
to what. The projects keep running as before, but now they're subject to your policies and budgets.

**Smarter App Builder.** Turns a conversation into a working application. Describe
your idea to :doc:`App Builder <smarter-framework/smarter-app-builder>`, and it brings an expert's eye to it, raising the
points that might never have occurred to you. Then it recommends a design, builds the application
with you step by step, and guides you until it is live in production.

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

Smarter is also a complete platform for teaching AI, for companies, universities and bootcamps. Students learn on the
same platform that they can use at work, with 24 ready-to-teach courses for everyone from non-programmers to platform
engineers:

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
   :caption: Smarter Docs

   smarter-platform
   smarter-framework
   smarter-resources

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
   :caption: Related Documentation

   Smarter Python SDK <https://docs.smarter-python.smarter.sh/>
   smarter-types <https://docs.smarter-types.smarter.sh/>
   cache-results <https://docs.cache-results.smarter.sh/>

.. toctree::
   :hidden:
   :maxdepth: 1
   :caption: External Resources

   external-links/support-smarter
   external-links/openapi
   external-links/manifest-reference
   external-links/json-schemas
   external-links/youtube
