Class Reference
===============

The Django app ``smarter.apps.backoffice.api`` is the way in for every program that works with Smarter: the command-line
interface, the SDKs, the VS Code extension and your own software. The pages below document its code, and
the :doc:`Smarter API </smarter-framework/smarter-api>` page explains how to use it.

.. image:: /_static/resources/api.svg
   :alt: On the left: The smarter CLI, at a terminal; The SDKs, Python, Node.js and Go; VS Code, manifests in the
         editor; Your pipelines, apply on every merge. In the middle, Smarter API: Knows who is calling; Checks what
         they may do; Validates each manifest; Records every request. On the right: Applications, LLMClient,
         Interview; Models and tools, Provider, MCPClient; Rules, Guardrail, Budget; Records, journal, logs, reports.
         One OpenAPI document describes it, and every platform serves its own copy.
   :width: 100%
   :class: img-bottom-margin

The app has four jobs:

- **The cli api**, under ``/api/v1/cli/``, applies, validates, describes, lists, deploys, undeploys and deletes
  resources, and returns their logs, example manifests and JSON Schemas. One set of urls serves every kind of
  :doc:`manifest </smarter-framework/smarter-manifests>`: a request's kind selects the broker that carries it out. See
  :doc:`CLI <code/cli>`.
- **Loading a repository of manifests** from GitHub finds its manifests, orders them by their dependencies and applies
  them one by one. The web console's Apply page and ``manage.py load_from_github`` share this code. A repository may give
  its folders to different owners, and hold scripts that prepare what its manifests need. See
  :doc:`Repository Loader <code/repository_loader>`.
- **Usage reports** show which commands were sent, by whom, with which API key, and what failed. They are computed from
  the :doc:`Smarter Journal </smarter-framework/smarter-api/smarter-journal>`, which records every command. See
  :doc:`Reports <code/reports>`.
- **Management commands** apply a manifest from the server's shell, create the feature switches, and verify the cli api and
  the DNS zones. See :doc:`Management Commands <code/commands>`.

A request to the cli api authenticates with a Smarter API key or a web console session. Example manifests and JSON Schemas
are public. The api's machine-readable description is its :doc:`OpenAPI document </smarter-framework/smarter-api/api-contract>`.

.. toctree::
   :maxdepth: 2

   code/cli
   code/commands
   code/enum
   code/reports
   code/repository_apply
   code/repository_loader
   code/repository_owners
   code/repository_scripts
   code/signals
   code/urls
