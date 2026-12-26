"""
Smarter App Builder: an assistant that interviews users about their requirements and builds AI applications (ADR-052).

App Builder is composed of ordinary Smarter resources: LLMClients, an Orchestrator, an MCPClient, a WebsearchPlugin and
Guardrails. Their manifests are in ``data/manifests/``, and ``manage.py initialize_app_builder`` applies them on behalf
of the Smarter admin. This Django app provides what those resources cannot:

- :mod:`~smarter.apps.frontoffice.appbuilder.models`: the projects of each user. A project has one permanent chat
  session, its files, such as ``docs/Design.md``, the recorded requirements and decisions, and the names of the Secrets
  that it needs.
- :mod:`~smarter.apps.frontoffice.appbuilder.assistant`: the tools with which the LLM reads and modifies a project.
- :mod:`~smarter.apps.frontoffice.appbuilder.folder`: synchronization with a local folder on the user's computer.
- :mod:`~smarter.apps.frontoffice.appbuilder.deboard`: exporting an app from Smarter, and removing it.
- :mod:`~smarter.apps.frontoffice.appbuilder.api.web`: the API of the web console page.
- :mod:`~smarter.apps.frontoffice.appbuilder.api.cli`: the API of ``smarter app connect``.
"""
