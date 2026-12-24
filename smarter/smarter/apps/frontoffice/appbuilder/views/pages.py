"""
App Builder's pages, which the single-page console serves (ADR-035): the user's projects, and one project.

Their api is :mod:`smarter.apps.frontoffice.appbuilder.api.web`, which answers 404 for a project that isn't the user's.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class AppBuilderView(ConsoleAppView):
    """The user's projects, ``/app-builder/``."""


class AppBuilderProjectView(ConsoleAppView):
    """One project: the chat with App Builder, and the design document, ``/app-builder/<hashed_id>/``."""


__all__ = ["AppBuilderProjectView", "AppBuilderView"]
