"""
The pages of App Builder in the web console: the list of projects, and the page of one project.

The web console is a single-page React application (ADR-035). Each view in ``pages.py`` returns the same application,
and the application displays the page that belongs to the URL. The views therefore contain no data. The application
loads the projects from :mod:`smarter.apps.frontoffice.appbuilder.api.web`, which returns ``404`` for a project that
belongs to another user.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class AppBuilderView(ConsoleAppView):
    """
    The page that lists the user's projects, at ``/app-builder/``.

    The sidebar of the web console links to this page, where the user opens an app or creates a new one. The view
    returns the web console's application, without any data. The application then loads the list from
    :class:`~smarter.apps.frontoffice.appbuilder.api.web.views.AppProjectListApiView`, which requires a signed-in user.
    """


class AppBuilderProjectView(ConsoleAppView):
    """
    The page of a single project, at ``/app-builder/<hashed_id>/``, where the user builds the app with App Builder.

    The page contains the conversation, the design document, the files and the architecture of the app. The view returns
    the web console's application for any ``hashed_id``, without checking that the project exists. The application loads
    the project from :class:`~smarter.apps.frontoffice.appbuilder.api.web.views.AppProjectDetailApiView`, which returns
    ``404`` if the project does not exist or belongs to another user.
    """


__all__ = ["AppBuilderProjectView", "AppBuilderView"]
