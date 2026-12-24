# pylint: disable=W0613
"""
This module contains views to implement the React.

Plugin list view in the Smarter Dashboard.
"""

from django.core.handlers.asgi import ASGIRequest
from django.db import models
from django.http import JsonResponse

from smarter.apps.backoffice.llmtool.caching import (
    invalidate_all_cached_plugins_for_user_profile,
)
from smarter.apps.backoffice.llmtool.manifest.controller import PluginController
from smarter.apps.backoffice.llmtool.models import Extension, PluginMeta
from smarter.apps.backoffice.llmtool.plugin.base import SmarterPluginError
from smarter.apps.backoffice.llmtool.serializers import PluginSerializer
from smarter.apps.core.account.api.web.listview import SmarterListApiView
from smarter.apps.core.account.api.web.listview.actions import (
    SmarterListActionRefusedError,
    SmarterListApiActionView,
    SmarterListApiCloneView,
    SmarterListApiDeleteView,
    SmarterListApiRenameView,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.apps.core.platform.pagination import (
    DEFAULT_SORT_FIELDS,
    ListViewPagination,
    paginate_listview,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .contract import ExtensionListItem, ExtensionListPage

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])

SORT_FIELDS = {
    **DEFAULT_SORT_FIELDS,
    "kind": "plugin_class",
    "selector": "plugin_selector_plugin__directive",
}
"""The columns of the Plugin list that it may be sorted by, and the fields that sort them."""

EXTENSION_SORT_FIELDS = {
    "displayName": "display_name",
    "description": "description",
    "publisher": "publisher",
    "version": "installed_version__version",
    "trustBadge": "trust_badge",
    "enabled": "enabled",
    "createdAt": "created_at",
    "updatedAt": "updated_at",
}
"""The columns of the Extension list that it may be sorted by, and the fields that sort them."""

EXTENSION_SEARCH_FIELDS = ("slug", "display_name", "description", "publisher")
"""The fields of an Extension that a search of the Extension list matches."""


class PluginListApiView(SmarterListApiView):
    """
    Render the plugin list view for the Smarter Workbench web console.

    This view displays all plugins available to the authenticated user as cards, providing a quick overview and access to plugin details.

    :param request: Django HTTP request object.
    :type request: ASGIRequest
    :param args: Additional positional arguments.
    :type args: tuple
    :param kwargs: Additional keyword arguments.
    :type kwargs: dict

    :returns: Rendered HTML page with a card for each plugin, or a 404 error page if the user is not authenticated.
    :rtype: HttpResponse
    """

    model = PluginMeta
    serializer_class = PluginSerializer
    listview_cache_kind = "Plugin"
    sort_fields = SORT_FIELDS
    select_related = (
        "plugin_selector_plugin",
        "plugin_prompt_plugin",
        "plugin_data_base_plugin__plugindatastatic",
        "plugin_data_base_plugin__plugindatasql",
        "plugin_data_base_plugin__plugindataapi",
    )


class PluginListApiExtensionsView(SmarterAuthenticatedNeverCachedWebView):
    """
    List the installed Extensions that the authenticated user's account may use, read-only.

    This is the api of the LLMTool list's Extensions tab. An extension is listed if it has an
    installed version and is available to the user's account, whether or not it is enabled:
    an LLMClient may list a disabled extension, whose tools are offered once an administrator
    enables it (see the LLMClient broker's ``resolve_extension()``). A superuser sees every
    installed extension.

    It has no clone, rename or delete: superusers manage extensions in the Extensions console.
    The response is paginated, searched and sorted like the plugin list's, with
    :func:`~smarter.apps.core.platform.pagination.paginate_listview`, and is an
    :class:`~smarter.apps.backoffice.llmtool.views.listview.contract.ExtensionListPage`, whose JSON Schema
    ``@smarter/llmtool-list`` generates its types from.
    """

    @property
    def formatted_class_name(self) -> str:
        """Returns a formatted string of the class name for logging purposes."""
        class_name = f"{__name__}.{PluginListApiExtensionsView.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    def available_extensions(self, request: ASGIRequest) -> models.QuerySet[Extension]:
        """
        Return the installed extensions that the user's account may use.

        This is the queryset form of :meth:`~smarter.apps.backoffice.llmtool.models.Extension.is_available_to`.

        :param request: The HTTP request, of an authenticated user.
        :returns: The extensions, every installed one for a superuser.
        """
        qs = Extension.objects.filter(installed_version__isnull=False).select_related("installed_version")
        qs = qs.defer("installed_version__archive")
        if request.user.is_superuser:  # type: ignore[union-attr]
            return qs
        account = self.user_profile.account  # type: ignore[union-attr]
        return qs.filter(models.Q(all_accounts=True) | models.Q(accounts=account)).distinct()

    def post(self, request: ASGIRequest, *args, **kwargs) -> JsonResponse:
        """
        Handle POST requests for a page of the extensions that the user may use.

        :param request: The HTTP request, whose query parameters are ``page``, ``page_size``,
            ``search`` and ``ordering``. See :func:`~smarter.apps.core.platform.pagination.paginate_listview`.
        :returns: An :class:`~smarter.apps.backoffice.llmtool.views.listview.contract.ExtensionListPage`:
            ``{"objects": [...], "pagination": {...}}``.
        :rtype: JsonResponse
        """
        logger.debug(
            "Listing the extensions available to user %s.",
            request.user.username if request.user else "None",  # type: ignore[union-attr]
        )
        extensions, pagination = paginate_listview(
            request,
            self.available_extensions(request).order_by("display_name"),
            search_fields=EXTENSION_SEARCH_FIELDS,
            sort_fields=EXTENSION_SORT_FIELDS,
        )
        page = ExtensionListPage(
            objects=[ExtensionListItem.from_model(extension) for extension in extensions],
            pagination=ListViewPagination.model_validate(pagination),
        )
        return JsonResponse(page.to_json())


class PluginListApiActionMixin(SmarterListApiActionView):
    """The plugin list's resource, for its clone, rename and delete apis."""

    model = PluginMeta
    serializer_class = PluginSerializer
    id_kwarg = "llmclient_id"
    kind_label = "Plugin"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """Invalidate the user's cached plugins."""
        invalidate_all_cached_plugins_for_user_profile(user_profile=user_profile)


class PluginListApiCloneView(PluginListApiActionMixin, SmarterListApiCloneView):
    """Clone a plugin that the user may read: its PluginMeta, and its selector, prompt and data."""

    def clone_row(self, user_profile: "UserProfile", row: models.Model, new_name: str) -> models.Model:
        """
        Clone the plugin.

        PluginMeta.clone() copies only the PluginMeta, whereas the plugin's clone() also copies its
        selector, prompt and data.

        :param user_profile: The clone's owner.
        :param row: The plugin's PluginMeta.
        :param new_name: The clone's name.
        :returns: The clone's PluginMeta.
        :raises SmarterListActionRefusedError: If the plugin isn't ready.
        :raises SmarterPluginError: If the plugin could not be cloned.
        """
        controller = PluginController(user_profile=user_profile, plugin_meta=row)  # type: ignore[arg-type]
        plugin = controller.plugin
        if not plugin or not plugin.ready:
            raise SmarterListActionRefusedError(f"Plugin with id {row.pk} is not ready, and cannot be cloned.")
        cloned_id = plugin.clone(new_name=new_name, user_profile=user_profile)
        if not cloned_id:
            raise SmarterPluginError(f"Plugin with id {row.pk} could not be cloned.")
        clone = PluginMeta.objects.get(id=cloned_id)
        return clone


class PluginListApiDeleteView(PluginListApiActionMixin, SmarterListApiDeleteView):
    """Delete a plugin that the user owns."""


class PluginListApiRenameView(PluginListApiActionMixin, SmarterListApiRenameView):
    """Rename a plugin that the user owns."""
