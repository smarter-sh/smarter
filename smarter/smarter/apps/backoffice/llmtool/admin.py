# pylint: disable=C0114,C0115
"""
The Django admin of plugins, which is read only.

Each kind of plugin has a list of its own, of a proxy of :class:`~smarter.apps.backoffice.llmtool.models.PluginMeta`,
e.g. :class:`PluginMetaSql`. A plugin's page shows its selector, its prompt settings and its data as inlines. A user
sees the plugins that they own, or administer. Plugins are changed by applying their manifests, not here.
"""

import re

from django.contrib import admin
from django.http import HttpRequest
from smarter_types import SAMPluginClasses

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user
from smarter.lib import logging

from .models import (
    PluginDataApi,
    PluginDataFileLibrary,
    PluginDataImageSearch,
    PluginDataSkill,
    PluginDataSql,
    PluginDataStatic,
    PluginDataWebsearch,
    PluginMeta,
    PluginPrompt,
    PluginSelector,
    PluginSelectorHistory,
)

logger = logging.getSmarterLogger(__name__)


# Register your models here.
class PluginSelectorInline(admin.StackedInline):
    """A plugin's selector, read only, on its page of the Django admin."""

    model = PluginSelector
    extra = 0  # This will not show extra empty forms

    # pylint: disable=W0212
    def get_readonly_fields(self, request: HttpRequest, obj=None):
        """
        Make every field of the model read-only.

        :param request: The admin request.
        :param obj: The object being edited, or None when adding one.
        :returns: The names of all of the model's fields.
        """
        return [f.name for f in self.model._meta.fields]


class PluginPromptInline(admin.StackedInline):
    """A plugin's prompt settings, read only, on its page of the Django admin."""

    model = PluginPrompt
    extra = 0  # This will not show extra empty forms

    # pylint: disable=W0212
    def get_readonly_fields(self, request: HttpRequest, obj=None):
        """
        Make every field of the model read-only.

        :param request: The admin request.
        :param obj: The object being edited, or None when adding one.
        :returns: The names of all of the model's fields.
        """
        return [f.name for f in self.model._meta.fields]


class PluginDataInline(admin.StackedInline):
    """A plugin's static data, read only, on its page of the Django admin."""

    model = PluginDataStatic
    extra = 0  # This will not show extra empty forms

    class Meta:
        verbose_name = "Plugin Data"
        verbose_name_plural = "Plugin Data"

    # pylint: disable=W0212
    def get_readonly_fields(self, request: HttpRequest, obj=None):
        """
        Make every field of the model read-only.

        :param request: The admin request.
        :param obj: The object being edited, or None when adding one.
        :returns: The names of all of the model's fields.
        """
        return [f.name for f in self.model._meta.fields]


class PluginDataApiInline(admin.StackedInline):
    """A plugin's request to a REST api, read only, on its page of the Django admin."""

    model = PluginDataApi
    extra = 0  # This will not show extra empty forms

    class Meta:
        verbose_name = "ApiPlugin Data"
        verbose_name_plural = "ApiPlugin Data"

    # pylint: disable=W0212
    def get_readonly_fields(self, request: HttpRequest, obj=None):
        """
        Make every field of the model read-only.

        :param request: The admin request.
        :param obj: The object being edited, or None when adding one.
        :returns: The names of all of the model's fields.
        """
        return [f.name for f in self.model._meta.fields]


class PluginDataSqlInline(admin.StackedInline):
    """A plugin's SQL query, read only, on its page of the Django admin."""

    model = PluginDataSql
    extra = 0  # This will not show extra empty forms

    class Meta:
        verbose_name = "SqlPlugin Data"
        verbose_name_plural = "SqlPlugin Data"

    # pylint: disable=W0212
    def get_readonly_fields(self, request: HttpRequest, obj=None):
        """
        Make every field of the model read-only.

        :param request: The admin request.
        :param obj: The object being edited, or None when adding one.
        :returns: The names of all of the model's fields.
        """
        return [f.name for f in self.model._meta.fields]


class PluginDataSkillInline(admin.StackedInline):
    """A plugin's skill, read only, on its page of the Django admin."""

    model = PluginDataSkill
    extra = 0  # This will not show extra empty forms

    class Meta:
        verbose_name = "SkillPlugin Data"
        verbose_name_plural = "SkillPlugin Data"

    # pylint: disable=W0212
    def get_readonly_fields(self, request: HttpRequest, obj=None):
        """
        Make every field of the model read-only.

        :param request: The admin request.
        :param obj: The object being edited, or None when adding one.
        :returns: The names of all of the model's fields.
        """
        return [f.name for f in self.model._meta.fields]


class PluginDataWebsearchInline(admin.StackedInline):
    """A plugin's web search settings, read only, on its page of the Django admin."""

    model = PluginDataWebsearch
    extra = 0  # This will not show extra empty forms

    class Meta:
        verbose_name = "WebsearchPlugin Data"
        verbose_name_plural = "WebsearchPlugin Data"

    # pylint: disable=W0212
    def get_readonly_fields(self, request: HttpRequest, obj=None):
        """
        Make every field of the model read-only.

        :param request: The admin request.
        :param obj: The object being edited, or None when adding one.
        :returns: The names of all of the model's fields.
        """
        return [f.name for f in self.model._meta.fields]


class PluginDataImageSearchInline(admin.StackedInline):
    """A plugin's image search settings, read only, on its page of the Django admin."""

    model = PluginDataImageSearch
    extra = 0  # This will not show extra empty forms

    class Meta:
        verbose_name = "ImageSearchPlugin Data"
        verbose_name_plural = "ImageSearchPlugin Data"

    # pylint: disable=W0212
    def get_readonly_fields(self, request: HttpRequest, obj=None):
        """
        Make every field of the model read-only.

        :param request: The admin request.
        :param obj: The object being edited, or None when adding one.
        :returns: The names of all of the model's fields.
        """
        return [f.name for f in self.model._meta.fields]


class PluginDataFileLibraryInline(admin.StackedInline):
    """A plugin's file library settings, read only, on its page of the Django admin."""

    model = PluginDataFileLibrary
    extra = 0  # This will not show extra empty forms

    class Meta:
        verbose_name = "FileLibraryPlugin Data"
        verbose_name_plural = "FileLibraryPlugin Data"

    # pylint: disable=W0212
    def get_readonly_fields(self, request: HttpRequest, obj=None):
        """
        Make every field of the model read-only.

        :param request: The admin request.
        :param obj: The object being edited, or None when adding one.
        :returns: The names of all of the model's fields.
        """
        return [f.name for f in self.model._meta.fields]


class PluginStaticAdmin(SmarterCustomerModelAdmin):
    """
    The Django admin of StaticPlugins, which is read only.

    A user sees the plugins that their ownership and role let them administer.
    """

    model = PluginMeta

    def plugin_name(self, obj):
        """
        Return the plugin's name with a space before each capital letter, for the list display.

        :param obj: The PluginMeta.
        :returns: The name, e.g. ``Everlasting Gobstopper`` for ``EverlastingGobstopper``.
        """
        name = obj.name
        formatted_name = re.sub(r"(?<!^)(?=[A-Z])", " ", name)
        return formatted_name

    inlines = [PluginSelectorInline, PluginPromptInline, PluginDataInline]

    # pylint: disable=W0212
    def get_readonly_fields(self, request: HttpRequest, obj=None):
        """
        Make every field of the model read-only.

        :param request: The admin request.
        :param obj: The object being edited, or None when adding one.
        :returns: The names of all of the model's fields.
        """
        return [f.name for f in self.model._meta.fields]

    list_display = ("id", "user_profile", "plugin_name", "version", "created_at", "updated_at")

    def get_queryset(self, request):
        """
        Return the StaticPlugins that the user may administer.

        :param request: The admin request.
        :returns: The PluginMetas, or none if the user can't be resolved.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return (
            PluginMeta.objects.with_ownership_permission_for(user=user)
            .filter(id__in=qs)
            .filter(plugin_class=SAMPluginClasses.STATIC.value)
        )


class PluginApiAdmin(SmarterCustomerModelAdmin):
    """
    The Django admin of ApiPlugins, which is read only.

    A user sees the plugins that their ownership and role let them administer.
    """

    model = PluginMeta

    def plugin_name(self, obj):
        """
        Return the plugin's name with a space before each capital letter, for the list display.

        :param obj: The PluginMeta.
        :returns: The name, e.g. ``Everlasting Gobstopper`` for ``EverlastingGobstopper``.
        """
        name = obj.name
        formatted_name = re.sub(r"(?<!^)(?=[A-Z])", " ", name)
        return formatted_name

    inlines = [PluginSelectorInline, PluginPromptInline, PluginDataApiInline]

    # pylint: disable=W0212
    def get_readonly_fields(self, request: HttpRequest, obj=None):
        """
        Make every field of the model read-only.

        :param request: The admin request.
        :param obj: The object being edited, or None when adding one.
        :returns: The names of all of the model's fields.
        """
        return [f.name for f in self.model._meta.fields]

    list_display = ("id", "user_profile", "plugin_name", "version", "created_at", "updated_at")

    def get_queryset(self, request):
        """
        Return the ApiPlugins that the user may administer.

        :param request: The admin request.
        :returns: The PluginMetas, or none if the user can't be resolved.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()

        return (
            PluginMeta.objects.with_ownership_permission_for(user=user)
            .filter(id__in=qs)
            .filter(plugin_class=SAMPluginClasses.API.value)
        )


class PluginSqlAdmin(SmarterCustomerModelAdmin):
    """
    The Django admin of SqlPlugins, which is read only.

    A user sees the plugins that their ownership and role let them administer.
    """

    model = PluginMeta

    def plugin_name(self, obj):
        """
        Return the plugin's name with a space before each capital letter, for the list display.

        :param obj: The PluginMeta.
        :returns: The name, e.g. ``Everlasting Gobstopper`` for ``EverlastingGobstopper``.
        """
        name = obj.name
        formatted_name = re.sub(r"(?<!^)(?=[A-Z])", " ", name)
        return formatted_name

    inlines = [PluginSelectorInline, PluginPromptInline, PluginDataSqlInline]

    # pylint: disable=W0212
    def get_readonly_fields(self, request: HttpRequest, obj=None):
        """
        Make every field of the model read-only.

        :param request: The admin request.
        :param obj: The object being edited, or None when adding one.
        :returns: The names of all of the model's fields.
        """
        return [f.name for f in self.model._meta.fields]

    list_display = ("id", "user_profile", "plugin_name", "version", "created_at", "updated_at")

    def get_queryset(self, request):
        """
        Return the SqlPlugins that the user may administer.

        :param request: The admin request.
        :returns: The PluginMetas, or none if the user can't be resolved.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return (
            PluginMeta.objects.with_ownership_permission_for(user=user)
            .filter(id__in=qs)
            .filter(plugin_class=SAMPluginClasses.SQL.value)
        )


class PluginSkillAdmin(SmarterCustomerModelAdmin):
    """
    The Django admin of SkillPlugins, which is read only.

    A user sees the plugins that their ownership and role let them administer.
    """

    model = PluginMeta

    def plugin_name(self, obj):
        """
        Return the plugin's name with a space before each capital letter, for the list display.

        :param obj: The PluginMeta.
        :returns: The name, e.g. ``Everlasting Gobstopper`` for ``EverlastingGobstopper``.
        """
        name = obj.name
        formatted_name = re.sub(r"(?<!^)(?=[A-Z])", " ", name)
        return formatted_name

    inlines = [PluginSelectorInline, PluginPromptInline, PluginDataSkillInline]

    # pylint: disable=W0212
    def get_readonly_fields(self, request: HttpRequest, obj=None):
        """
        Make every field of the model read-only.

        :param request: The admin request.
        :param obj: The object being edited, or None when adding one.
        :returns: The names of all of the model's fields.
        """
        return [f.name for f in self.model._meta.fields]

    list_display = ("id", "user_profile", "plugin_name", "version", "created_at", "updated_at")

    def get_queryset(self, request):
        """
        Return the SkillPlugins that the user may administer.

        :param request: The admin request.
        :returns: The PluginMetas, or none if the user can't be resolved.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return (
            PluginMeta.objects.with_ownership_permission_for(user=user)
            .filter(id__in=qs)
            .filter(plugin_class=SAMPluginClasses.SKILL.value)
        )


class PluginWebsearchAdmin(SmarterCustomerModelAdmin):
    """
    The Django admin of WebsearchPlugins, which is read only.

    A user sees the plugins that their ownership and role let them administer.
    """

    model = PluginMeta

    def plugin_name(self, obj):
        """
        Return the plugin's name with a space before each capital letter, for the list display.

        :param obj: The PluginMeta.
        :returns: The name, e.g. ``Everlasting Gobstopper`` for ``EverlastingGobstopper``.
        """
        name = obj.name
        formatted_name = re.sub(r"(?<!^)(?=[A-Z])", " ", name)
        return formatted_name

    inlines = [PluginSelectorInline, PluginPromptInline, PluginDataWebsearchInline]

    # pylint: disable=W0212
    def get_readonly_fields(self, request: HttpRequest, obj=None):
        """
        Make every field of the model read-only.

        :param request: The admin request.
        :param obj: The object being edited, or None when adding one.
        :returns: The names of all of the model's fields.
        """
        return [f.name for f in self.model._meta.fields]

    list_display = ("id", "user_profile", "plugin_name", "version", "created_at", "updated_at")

    def get_queryset(self, request):
        """
        Return the WebsearchPlugins that the user may administer.

        :param request: The admin request.
        :returns: The PluginMetas, or none if the user can't be resolved.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return (
            PluginMeta.objects.with_ownership_permission_for(user=user)
            .filter(id__in=qs)
            .filter(plugin_class=SAMPluginClasses.WEBSEARCH.value)
        )


class PluginImageSearchAdmin(SmarterCustomerModelAdmin):
    """
    The Django admin of ImageSearchPlugins, which is read only.

    A user sees the plugins that their ownership and role let them administer.
    """

    model = PluginMeta

    def plugin_name(self, obj):
        """
        Return the plugin's name with a space before each capital letter, for the list display.

        :param obj: The PluginMeta.
        :returns: The name, e.g. ``Everlasting Gobstopper`` for ``EverlastingGobstopper``.
        """
        name = obj.name
        formatted_name = re.sub(r"(?<!^)(?=[A-Z])", " ", name)
        return formatted_name

    inlines = [PluginSelectorInline, PluginPromptInline, PluginDataImageSearchInline]

    # pylint: disable=W0212
    def get_readonly_fields(self, request: HttpRequest, obj=None):
        """
        Make every field of the model read-only.

        :param request: The admin request.
        :param obj: The object being edited, or None when adding one.
        :returns: The names of all of the model's fields.
        """
        return [f.name for f in self.model._meta.fields]

    list_display = ("id", "user_profile", "plugin_name", "version", "created_at", "updated_at")

    def get_queryset(self, request):
        """
        Return the ImageSearchPlugins that the user may administer.

        :param request: The admin request.
        :returns: The PluginMetas, or none if the user can't be resolved.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return (
            PluginMeta.objects.with_ownership_permission_for(user=user)
            .filter(id__in=qs)
            .filter(plugin_class=SAMPluginClasses.IMAGE_SEARCH.value)
        )


class PluginFileLibraryAdmin(SmarterCustomerModelAdmin):
    """
    The Django admin of FileLibraryPlugins, which is read only.

    A user sees the plugins that their ownership and role let them administer.
    """

    model = PluginMeta

    def plugin_name(self, obj):
        """
        Return the plugin's name with a space before each capital letter, for the list display.

        :param obj: The PluginMeta.
        :returns: The name, e.g. ``Everlasting Gobstopper`` for ``EverlastingGobstopper``.
        """
        name = obj.name
        formatted_name = re.sub(r"(?<!^)(?=[A-Z])", " ", name)
        return formatted_name

    inlines = [PluginSelectorInline, PluginPromptInline, PluginDataFileLibraryInline]

    # pylint: disable=W0212
    def get_readonly_fields(self, request: HttpRequest, obj=None):
        """
        Make every field of the model read-only.

        :param request: The admin request.
        :param obj: The object being edited, or None when adding one.
        :returns: The names of all of the model's fields.
        """
        return [f.name for f in self.model._meta.fields]

    list_display = ("id", "user_profile", "plugin_name", "version", "created_at", "updated_at")

    def get_queryset(self, request):
        """
        Return the FileLibraryPlugins that the user may administer.

        :param request: The admin request.
        :returns: The PluginMetas, or none if the user can't be resolved.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return (
            PluginMeta.objects.with_ownership_permission_for(user=user)
            .filter(id__in=qs)
            .filter(plugin_class=SAMPluginClasses.FILE_LIBRARY.value)
        )


class PluginSelectionHistoryAdmin(SmarterCustomerModelAdmin):
    """
    Plugin Selection History model admin.

    This descends from
    PluginSelector, so visibility is determined by the parent Plugin and role.
    """

    model = PluginSelectorHistory
    search_fields = ("search_term", "session_key", "plugin_selector__plugin__name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    list_display = (
        "created_at",
        "updated_at",
        "plugin_selector",
        "search_term",
        "session_key",
        "messages",
    )

    def get_queryset(self, request):
        """
        Return the records of the plugins that the user may administer.

        :param request: The admin request.
        :returns: The records, or none if the user can't be resolved.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        plugins = PluginMeta.objects.with_ownership_permission_for(user=user)
        return qs.filter(plugin_selector__plugin__in=plugins)


# Plugin Models
class PluginMetaStatic(PluginMeta):
    """A proxy of PluginMeta, so that the admin site lists static plugins on their own page."""

    class Meta:
        proxy = True
        verbose_name = "Plugin Meta (Static)"
        verbose_name_plural = "Plugin Meta (Static)"


class PluginMetaApi(PluginMeta):
    """A proxy of PluginMeta, so that the admin site lists API plugins on their own page."""

    class Meta:
        proxy = True
        verbose_name = "Plugin Meta (API)"
        verbose_name_plural = "Plugin Meta (API)"


class PluginMetaSql(PluginMeta):
    """A proxy of PluginMeta, so that the admin site lists SQL plugins on their own page."""

    class Meta:
        proxy = True
        verbose_name = "Plugin Meta (SQL)"
        verbose_name_plural = "Plugin Meta (SQL)"


class PluginMetaSkill(PluginMeta):
    """A proxy of PluginMeta, so that the admin site lists skill plugins on their own page."""

    class Meta:
        proxy = True
        verbose_name = "Plugin Meta (Skill)"
        verbose_name_plural = "Plugin Meta (Skill)"


class PluginMetaWebsearch(PluginMeta):
    """A proxy of PluginMeta, so that the admin site lists web search plugins on their own page."""

    class Meta:
        proxy = True
        verbose_name = "Plugin Meta (Websearch)"
        verbose_name_plural = "Plugin Meta (Websearch)"


class PluginMetaImageSearch(PluginMeta):
    """A proxy of PluginMeta, so that the admin site lists image search plugins on their own page."""

    class Meta:
        proxy = True
        verbose_name = "Plugin Meta (Image Search)"
        verbose_name_plural = "Plugin Meta (Image Search)"


class PluginMetaFileLibrary(PluginMeta):
    """A proxy of PluginMeta, so that the admin site lists file library plugins on their own page."""

    class Meta:
        proxy = True
        verbose_name = "Plugin Meta (File Library)"
        verbose_name_plural = "Plugin Meta (File Library)"


smarter_restricted_admin_site.register(PluginMetaStatic, PluginStaticAdmin)
smarter_restricted_admin_site.register(PluginMetaApi, PluginApiAdmin)
smarter_restricted_admin_site.register(PluginMetaSql, PluginSqlAdmin)
smarter_restricted_admin_site.register(PluginMetaSkill, PluginSkillAdmin)
smarter_restricted_admin_site.register(PluginMetaWebsearch, PluginWebsearchAdmin)
smarter_restricted_admin_site.register(PluginMetaImageSearch, PluginImageSearchAdmin)
smarter_restricted_admin_site.register(PluginMetaFileLibrary, PluginFileLibraryAdmin)
smarter_restricted_admin_site.register(PluginSelectorHistory, PluginSelectionHistoryAdmin)

# pylint: disable=wrong-import-position
from .extension.admin import ExtensionAdmin  # noqa: E402
from .models import Extension  # noqa: E402

smarter_restricted_admin_site.register(Extension, ExtensionAdmin)
