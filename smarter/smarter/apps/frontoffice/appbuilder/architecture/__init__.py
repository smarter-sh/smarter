"""
An app's architecture (ADR-052, decision 16): what the app is built from, and what it runs on.

- :mod:`~smarter.apps.frontoffice.appbuilder.architecture.plan`: the tree that the app's manifests describe, read from
  their text alone, so that there is one before anything is applied.
- :mod:`~smarter.apps.frontoffice.appbuilder.architecture.drawing`: that tree as ``docs/ARCHITECTURE.svg``, a picture in
  the app's repository, which a worker draws again whenever a manifest changes.
- :mod:`~smarter.apps.frontoffice.appbuilder.architecture.tree`: the tree as the web console shows it in that file's place,
  with what the platform has of it now.
"""
