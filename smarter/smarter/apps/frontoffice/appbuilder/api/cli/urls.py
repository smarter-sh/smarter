"""
URL configuration of the api of ``smarter app connect``.

These are mounted at ``/api/v1/cli/app/`` while ``smarter_settings.app_appbuilder_enable`` is true:

- ``connect/``: connect a folder to one of the api key's user's projects.
- ``sync/``: compare the folder with the project.
- ``next/``: wait for the next thing to do in the folder.
- ``result/``: say what became of it.
- ``disconnect/``: end the connection.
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
    """Reverse view names of the api of ``smarter app connect``."""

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
