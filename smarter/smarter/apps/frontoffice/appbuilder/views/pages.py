"""
Views of App Builder's pages, which are part of the single-page web console (ADR-035).

These views serve only the console application. The pages load their data from
:mod:`smarter.apps.frontoffice.appbuilder.api.web`, which returns ``404`` for a project that does not belong to the
user.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class AppBuilderView(ConsoleAppView):
    """The list of the user's projects, at ``/app-builder/``."""


class AppBuilderProjectView(ConsoleAppView):
    """The page of a single project, at ``/app-builder/<hashed_id>/``."""


__all__ = ["AppBuilderProjectView", "AppBuilderView"]
