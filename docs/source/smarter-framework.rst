Smarter Development Framework
=============================

The Smarter Development Framework is an opinionated, cloud-native application
framework for building, deploying, and managing AI-powered applications at scale. It is everything that a
programmer needs to build on a Smarter platform: call it from code, extend it, and put its AI applications
in front of people.
Developers declare AI resources, services, configurations, and dependencies in
:doc:`Smarter Manifests <smarter-framework/smarter-manifests>`, a standardized YAML
specification, and the platform does the rest: deployment, governance, cost
management, versioning, and operations.

Around the platform is an ecosystem of open-source packages, each published to the
registry its users already know: PyPI, npm, Homebrew, APT, Chocolatey, the VS Code
Marketplace, Docker Hub, Artifact Hub, and Go modules. Every one of them is a client
of the same :doc:`Smarter API <smarter-framework/smarter-api>` and its
:doc:`OpenAPI contract <smarter-framework/smarter-openapi>`, or a building block that
the platform and those clients share. :doc:`Open-Source Packages <smarter-framework/open-source-packages>` lists them all.

.. image:: _static/smarter-ecosystem.svg
   :alt: The Smarter platform at the center, surrounded by its open-source packages: the CLI and
         VS Code extension, the Python, Go and Node.js SDKs, the shared Python libraries
         smarter-types and cache-results, the npm chat and widget components, the website
         integrations, Smarter Extensions, and the platform's Docker image and Helm chart.
   :width: 100%
   :class: img-bottom-margin

What you use depends on what you want to do:

.. list-table::
   :widths: 32 68

   * - Call Smarter from your software
     - The :doc:`API <smarter-framework/smarter-api>`, from any language, or the
       :doc:`SDKs <smarter-framework/smarter-sdks>` for Python, Node.js and Go
   * - Work from a terminal, a script or an editor
     - The :doc:`CLI <smarter-framework/smarter-cli>` and the :doc:`VS Code extension <smarter-framework/vs-code-extension>`
   * - Generate a client for another language
     - The :doc:`OpenAPI contract <smarter-framework/smarter-openapi>`
   * - Declare AI resources as code
     - :doc:`Manifests <smarter-framework/smarter-manifests>`
   * - Add a chat to your own web page
     - :doc:`Smarter Chat <smarter-framework/smarter-chat>`
   * - Add a chat to WordPress, Drupal, Shopify or a documentation site
     - The :doc:`integrations <smarter-framework/smarter-integrations>`
   * - Give an LLM a new tool, or act on what happens in the platform
     - :doc:`Extensibility <smarter-framework/extensibility>`: Extensions, Django signals and annotations

To work on Smarter itself, see :doc:`smarter-development`.

.. toctree::
   :maxdepth: 1

   Overview <smarter-framework/apis-and-sdks>
   smarter-framework/smarter-api
   smarter-framework/smarter-cli
   smarter-framework/smarter-openapi
   smarter-framework/smarter-manifests
   smarter-framework/smarter-sdks
   smarter-framework/smarter-chat
   smarter-framework/smarter-integrations
   smarter-framework/extensibility
   smarter-framework/vs-code-extension
   smarter-framework/open-source-packages
   smarter-development
