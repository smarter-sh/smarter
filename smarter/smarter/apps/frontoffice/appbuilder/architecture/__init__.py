"""
Architecture: what an app is built from, drawn as a tree of its resources (ADR-052, decision 16).

An app consists of resources that use one another. For example, a clinic's LLMClient uses a Guardrail, and Smarter
creates a DNS record, a TLS certificate and a Kubernetes ingress to serve the LLMClient on its own hostname. The
manifests describe all of this, spread over several YAML files. The ``architecture`` package shows it in one picture, so
that the user can see the whole app, and check that nothing is missing.

**What it provides**

The package draws the same tree in two forms:

- **A file in the app's repository**, ``docs/ARCHITECTURE.svg``. It shows the design of the app, and can be displayed
  anywhere, for example on GitHub.
- **An interactive tree in the web console**. It also shows the status of each resource on the platform.

**How it works**

1. :mod:`~smarter.apps.frontoffice.appbuilder.architecture.plan` reads the app's manifests, and builds the tree of the
   resources that they declare. It uses only the manifests, so the tree is available before the user has applied
   anything.
2. :mod:`~smarter.apps.frontoffice.appbuilder.architecture.drawing` draws the tree as ``docs/ARCHITECTURE.svg``. Smarter
   redraws the file whenever a manifest changes.
3. :mod:`~smarter.apps.frontoffice.appbuilder.architecture.tree` adds the current status of each resource to the tree,
   when the web console requests it.
"""
