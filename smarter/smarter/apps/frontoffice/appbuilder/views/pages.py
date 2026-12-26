"""
The pages of App Builder in the web console: the list of projects, and the page of one project.

The web console is a single-page React application (ADR-035). Each view in ``pages.py`` returns the same application,
and the application displays the page that belongs to the URL. The views therefore contain no data. The application
loads the projects from :mod:`smarter.apps.frontoffice.appbuilder.api.web`, which returns ``404`` for a project that
belongs to another user.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class AppBuilderView(ConsoleAppView):
    """The list of the user's projects, at ``/app-builder/``."""


class AppBuilderProjectView(ConsoleAppView):
    """The page of a single project, with its conversation, files and architecture, at ``/app-builder/<hashed_id>/``."""


__all__ = ["AppBuilderProjectView", "AppBuilderView"]
