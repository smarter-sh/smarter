"""
The URLs of the ``smarter app connect`` API.

- ``connect/``: connect a folder to a project owned by the API key's user.
- ``sync/``: synchronize the folder with the project.
- ``next/``: long-poll for the next operation to perform in the folder.
- ``result/``: submit the result of an operation.
- ``disconnect/``: close the connection.

Smarter mounts the URLs at ``/api/v1/cli/app/`` when ``smarter_settings.app_appbuilder_enable`` is true.
"""

from django.urls import path

from smarter.common.utils import to_snake_case

from .views import (
    AppConnectApiView,
    AppDisconnectApiView,
    AppNextApiView,
    AppResultApiView,
    AppSyncApiView,
)

app_name = "appbuilder_cli"


class AppBuilderCliReverseNames:
    """
    The names of the URL patterns of the ``smarter app connect`` API.

    To get the URL of an endpoint, pass ``namespace`` and one of the names to
    :func:`~smarter.lib.django.shortcuts.reverse`.
    """

    namespace = f"api:v1:{app_name}"

    connect = to_snake_case(AppConnectApiView.__name__)
    sync = to_snake_case(AppSyncApiView.__name__)
    next = to_snake_case(AppNextApiView.__name__)
    result = to_snake_case(AppResultApiView.__name__)
    disconnect = to_snake_case(AppDisconnectApiView.__name__)


urlpatterns = [
    path("connect/", AppConnectApiView.as_view(), name=AppBuilderCliReverseNames.connect),
    path("sync/", AppSyncApiView.as_view(), name=AppBuilderCliReverseNames.sync),
    path("next/", AppNextApiView.as_view(), name=AppBuilderCliReverseNames.next),
    path("result/", AppResultApiView.as_view(), name=AppBuilderCliReverseNames.result),
    path("disconnect/", AppDisconnectApiView.as_view(), name=AppBuilderCliReverseNames.disconnect),
]
