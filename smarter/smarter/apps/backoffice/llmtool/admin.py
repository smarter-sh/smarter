# pylint: disable=C0114,C0115
"""Plugin admin."""

import re

from django.contrib import admin
from django.http import HttpRequest
from smarter_types import SAMPluginClasses

from smarter.apps.core.account.admin_site import (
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
    """Inline form for Plugin."""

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
    """Inline form for Plugin."""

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
    """Inline form for Plugin."""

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
    """Inline form for Plugin."""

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
    """Inline form for Plugin."""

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
    """Inline form for Plugin."""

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
    """Inline form for Plugin."""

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
    """Inline form for Plugin."""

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
    """Inline form for Plugin."""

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
    Plugin model admin.

    This is a primary Smarter resource, that descends
    directly from MetaDataWithOwnershipModel. Visibility of Plugins is
    determined by ownership and role.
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
        """Visibility is determined by ownership and role."""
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
    Plugin model admin.

    This is a primary Smarter resource, that descends
    directly from MetaDataWithOwnershipModel. Visibility of Plugins is
    determined by ownership and role.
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
        """Visibility is determined by ownership and role."""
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
    Plugin model admin.

    This is a primary Smarter resource, that descends
    directly from MetaDataWithOwnershipModel. Visibility of Plugins is
    determined by ownership and role.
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
        """Visibility is determined by ownership and role."""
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
    Plugin model admin.

    This is a primary Smarter resource, that descends
    directly from MetaDataWithOwnershipModel. Visibility of Plugins is
    determined by ownership and role.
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
        """Visibility is determined by ownership and role."""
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
    Plugin model admin.

    This is a primary Smarter resource, that descends
    directly from MetaDataWithOwnershipModel. Visibility of Plugins is
    determined by ownership and role.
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
        """Visibility is determined by ownership and role."""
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
    Plugin model admin.

    This is a primary Smarter resource, that descends
    directly from MetaDataWithOwnershipModel. Visibility of Plugins is
    determined by ownership and role.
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
        """Visibility is determined by ownership and role."""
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
    Plugin model admin.

    This is a primary Smarter resource, that descends
    directly from MetaDataWithOwnershipModel. Visibility of Plugins is
    determined by ownership and role.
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
        """Visibility is determined by ownership and role."""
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
        """Visibility is determined by ownership of the parent Plugin and role."""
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
