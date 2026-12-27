"""
The APIs of App Builder: how the web console, the Smarter CLI and other programs work with a user's projects.

- :mod:`~smarter.apps.frontoffice.appbuilder.api.web` serves App Builder's page in the web console, and may change
  together with the page.
- :mod:`~smarter.apps.frontoffice.appbuilder.api.v1` is the public API, for programs such as the Smarter extension for
  VS Code. Its format is stable.
- :mod:`~smarter.apps.frontoffice.appbuilder.api.cli` serves ``smarter app connect``, which synchronizes a project with
  a folder on the user's computer.

All three find a project with :func:`~smarter.apps.frontoffice.appbuilder.projects.project_of`, which returns only the
projects that the user owns. The user's conversation with App Builder uses a fourth API: the chat API of App Builder's
LLMClient.
"""
