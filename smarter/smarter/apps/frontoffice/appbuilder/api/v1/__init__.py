"""
The public API of App Builder, served under ``/api/v1/app-builder/`` (ADR-057).

Programs other than the web console use this API to work with a user's projects. For example, the Smarter extension for
VS Code shows App Builder beside the user's code. Such a program is updated on its user's schedule, and communicates
with platforms of several versions, so the format of the public API is stable, and is part of the platform's OpenAPI
document.

A client can list, create, rename and read projects, read a project's files, save Secrets, apply manifests, cancel the
team's run, and receive a project's events. Exporting and deleting an app are available only in the web console.

- :mod:`~smarter.apps.frontoffice.appbuilder.api.v1.contract` defines the responses, as Pydantic models.
- :mod:`~smarter.apps.frontoffice.appbuilder.api.v1.views` implements the endpoints.
- :mod:`~smarter.apps.frontoffice.appbuilder.api.v1.urls` maps their URLs.
"""
