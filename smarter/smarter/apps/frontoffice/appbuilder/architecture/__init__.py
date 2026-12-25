"""
An app's architecture: its resources, and the infrastructure that they run on (ADR-052, decision 16).

- :mod:`~smarter.apps.frontoffice.appbuilder.architecture.plan` builds the resource tree that the app's manifests
  describe. It reads only the manifests, so the tree is available before anything has been applied.
- :mod:`~smarter.apps.frontoffice.appbuilder.architecture.drawing` renders that tree as ``docs/ARCHITECTURE.svg``, an
  image in the app's repository, which is regenerated whenever a manifest changes.
- :mod:`~smarter.apps.frontoffice.appbuilder.architecture.tree` builds the interactive version of the tree that the web
  console displays in place of that file, with the current status of each resource on the platform.
"""
