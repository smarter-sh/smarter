"""
URL configuration of the plugins REST api, mounted at ``/api/v1/plugins/``.

It has the list of plugins, one plugin, its clone, and the upload of a manifest file. See
:mod:`smarter.apps.backoffice.llmtool.api.v1.views`.
"""

from django.http import HttpRequest
from django.urls import path
from django.views import View

from .const import namespace
from .views import (
    PluginCloneView,
    PluginListView,
    PluginUploadView,
    PluginView,
)

app_name = namespace


class RequestRouter(View):
    """
    Routes the collection's url by HTTP method.

    A ``POST`` creates a plugin (:class:`~smarter.apps.backoffice.llmtool.api.v1.views.PluginView`), and any other
    method lists them (:class:`~smarter.apps.backoffice.llmtool.api.v1.views.PluginListView`).
    """

    def dispatch(self, request: HttpRequest, *args, **kwargs):
        """
        Send a POST to :class:`PluginView`, which creates a plugin, and any other method to :class:`PluginListView`.

        :param request: The request.
        :param args: Positional arguments from the url.
        :param kwargs: Keyword arguments from the url.
        :returns: The response of the view that handled the request.
        """
        if request and isinstance(request.method, str) and request.method.lower() == "post":
            return PluginView.as_view()(request, *args, **kwargs)
        return PluginListView.as_view()(request, *args, **kwargs)


urlpatterns = [
    path("", RequestRouter.as_view(), name="plugins_list_view"),
    path(
        "<int:plugin_id>/",
        PluginView.as_view(),
        name="plugin_view",
    ),
    path(
        "<int:plugin_id>/clone/<str:new_name>",
        PluginCloneView.as_view(),
        name="plugin_clone_view",
    ),
    path("upload/", PluginUploadView.as_view(), name="plugin_upload"),
]
