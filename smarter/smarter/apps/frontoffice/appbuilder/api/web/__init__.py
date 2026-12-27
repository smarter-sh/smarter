"""
The API of the web console's App Builder page, served under ``/api/web/appbuilder/``.

The page lists the user's apps, and displays one app at a time: its conversation, design, files, architecture and team.
The API provides the data, and carries out the user's commands, such as Apply. Only the web console uses this API, so
the two can change together. Other programs use the public API, in :mod:`smarter.apps.frontoffice.appbuilder.api.v1`.

- :mod:`~smarter.apps.frontoffice.appbuilder.api.web.contract` defines the requests and responses, as Pydantic models.
- :mod:`~smarter.apps.frontoffice.appbuilder.api.web.views` implements the endpoints.
- :mod:`~smarter.apps.frontoffice.appbuilder.api.web.urls` maps their URLs.
"""
