"""
Smarter App Builder: the assistant that interviews a person and builds their Smarter app with them (ADR-052).

App Builder is made of Smarter's own resources: an LLMClient, its MCPClient and its Guardrails, whose manifests are in
``data/manifests/`` and which ``manage.py initialize_app_builder`` applies as the Smarter admin's. This app adds what
those resources can't hold:

- :mod:`~smarter.apps.frontoffice.appbuilder.models`: a person's projects, each with one permanent chat session, its
  files, e.g. ``docs/Design.md``, and what was required and decided.
- :mod:`~smarter.apps.frontoffice.appbuilder.assistant`: the tools with which the LLM writes them.
- :mod:`~smarter.apps.frontoffice.appbuilder.api.web`: the console page's api.
"""
