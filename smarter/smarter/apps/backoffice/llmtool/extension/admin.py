"""
The Django admin console of Smarter Extensions: a read-only view, for superusers only.

Extensions are managed in the web console's Extensions pages, at ``/extensions/``
(:mod:`smarter.apps.backoffice.llmtool.extension.views`): browsing the registry, installing,
uploading, configuring, enabling, updating, rolling back and uninstalling. The admin
lists the installed extensions, with their versions, trust badges and resources, and
links each one to its page in the console.
"""

from django.contrib import admin
from django.http import HttpRequest
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from smarter.apps.backoffice.llmtool.models import (
    Extension,
    ExtensionResource,
    ExtensionVersion,
)
from smarter.apps.core.account.admin.site import SmarterSuperUserOnlyModelAdmin

from .views import detail_url, list_url

TEMPLATES = "admin/llmtool/extension/"
"""The folder of the admin's own templates."""

BADGE_COLORS = {"official": "#0b6e4f", "verified": "#1f5fbf", "community": "#6c757d", "unverified": "#b8860b"}
"""The background color of each trust badge."""


def badge_html(badge: str, label: str) -> str:
    """
    Return a trust badge as a small colored label.

    :param badge: The trust badge, e.g. ``official``, which picks the label's color. An unknown
        badge is gray.
    :param label: The label's text, escaped by ``format_html``.
    :returns: The label's html.
    """
    return format_html(
        '<span style="background:{};color:#fff;border-radius:4px;padding:1px 6px;font-size:11px;white-space:nowrap">{}</span>',
        BADGE_COLORS.get(badge, "#6c757d"),
        label,
    )


class ReadOnlyInline(admin.TabularInline):
    """
    An inline of the Django admin whose rows can't be added, changed or deleted.

    Extensions are managed in the web console, so the admin only shows them.
    """

    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        """
        Deny adding rows.

        :param request: The admin request.
        :param obj: The parent object being edited.
        :returns: False.
        """
        return False

    def has_change_permission(self, request, obj=None):
        """
        Deny changing rows.

        :param request: The admin request.
        :param obj: The parent object being edited.
        :returns: False.
        """
        return False


class ExtensionVersionInline(ReadOnlyInline):
    """The installed versions of an extension, on its page of the Django admin."""

    model = ExtensionVersion
    fields = ("version", "sha256", "source_url", "installed_by", "created_at")
    readonly_fields = fields


class ExtensionResourceInline(ReadOnlyInline):
    """The SAM resources that an extension created, on its page of the Django admin."""

    model = ExtensionResource
    fields = ("kind", "name", "user_profile", "version", "managed")
    readonly_fields = fields


class UpdateAvailableFilter(admin.SimpleListFilter):
    """
    Filters the extensions by whether the registry offers an update.

    It compares versions in Python, because the database can't order them.
    """

    title = "update available"
    parameter_name = "update_available"

    def lookups(self, request, model_admin):
        """
        Offer the one choice, ``yes``.

        :param request: The admin request.
        :param model_admin: The model admin.
        :returns: The filter's choices.
        """
        return (("yes", "Yes"),)

    def queryset(self, request, queryset):
        """
        Keep only the extensions with an update available, when ``yes`` is chosen.

        ``update_available`` is a property, not a field, so each extension is checked in Python.

        :param request: The admin request.
        :param queryset: The extensions.
        :returns: The filtered extensions, or all of them when the filter is not chosen.
        """
        if self.value() == "yes":
            return queryset.filter(pk__in=[extension.pk for extension in queryset if extension.update_available])
        return queryset


class ExtensionAdmin(SmarterSuperUserOnlyModelAdmin):
    """
    The Django admin of the installed extensions, which is read only.

    Each extension links to its page in the web console, where a superuser can update, configure, disable or uninstall
    it.
    """

    change_list_template = TEMPLATES + "change_list.html"
    change_form_template = TEMPLATES + "change_form.html"
    inlines = (ExtensionVersionInline, ExtensionResourceInline)
    list_display = ("display_name", "slug", "installed", "update", "badge", "enabled", "source", "has_error", "manage")
    list_filter = ("enabled", "trust_badge", "source", UpdateAvailableFilter)
    search_fields = ("slug", "display_name", "publisher", "description")
    actions = None
    fieldsets = (
        (None, {"fields": ("display_name", "slug", "description", "publisher", "badge", "source", "enabled", "error")}),
        ("Versions", {"fields": ("installed", "latest_version", "latest_checked_at")}),
        ("Availability", {"fields": ("all_accounts", "accounts")}),
        ("Documentation", {"fields": ("documentation",)}),
    )
    readonly_fields = (
        "display_name",
        "slug",
        "description",
        "publisher",
        "badge",
        "source",
        "enabled",
        "error",
        "installed",
        "latest_version",
        "latest_checked_at",
        "all_accounts",
        "accounts",
        "documentation",
    )

    # -------------------------------------------------------------------------
    # columns and read-only fields
    # -------------------------------------------------------------------------
    @admin.display(description="installed")
    def installed(self, obj: Extension) -> str:
        """
        Return the installed version, or ``-``.

        :param obj: The extension.
        :returns: The version.
        """
        return obj.installed_version.version if obj.installed_version else "-"

    @admin.display(description="update")
    def update(self, obj: Extension) -> str:
        """
        Return the registry's newer version, highlighted, or ``-`` if no update is available.

        :param obj: The extension.
        :returns: The version, as HTML.
        """
        if obj.update_available:
            return format_html('<strong style="color:#b8860b">{} available</strong>', obj.latest_version)
        return "-"

    @admin.display(description="trust", ordering="trust_badge")
    def badge(self, obj: Extension) -> str:
        """
        Return the extension's trust badge as a colored label.

        :param obj: The extension.
        :returns: The label, as HTML.
        """
        return badge_html(obj.trust_badge, obj.get_trust_badge_display())  # type: ignore[attr-defined]

    @admin.display(description="error", boolean=True)
    def has_error(self, obj: Extension) -> bool:
        """
        Return whether the extension has an error.

        :param obj: The extension.
        :returns: True if it does.
        """
        return bool(obj.error)

    @admin.display(description="console")
    def manage(self, obj: Extension) -> str:
        """
        Return a link to the extension's page in the web console.

        :param obj: The extension.
        :returns: The link, as HTML.
        """
        return format_html('<a href="{}">Manage</a>', detail_url(obj.slug))

    @admin.display(description="documentation")
    def documentation(self, obj: Extension) -> str:
        """
        Return the installed version's rendered documentation, or ``-``.

        :param obj: The extension.
        :returns: The documentation, as HTML.
        """
        if obj.installed_version is None:
            return "-"
        # docs_html is rendered with raw html and file inclusion disabled: see .docs.
        return mark_safe(obj.installed_version.docs_html or "-")  # nosec B308 B703

    # -------------------------------------------------------------------------
    # permissions: extensions are managed in the web console
    # -------------------------------------------------------------------------
    def has_add_permission(self, request: HttpRequest, obj=None) -> bool:
        """
        Deny adding extensions here: they are installed in the web console.

        :param request: The admin request.
        :param obj: Unused.
        :returns: False.
        """
        return False

    def has_change_permission(self, request: HttpRequest, obj=None) -> bool:
        """
        Deny changing extensions here: they are configured in the web console.

        :param request: The admin request.
        :param obj: The extension.
        :returns: False.
        """
        return False

    def has_delete_permission(self, request: HttpRequest, obj=None) -> bool:
        """
        Deny deleting extensions here: they are uninstalled in the web console.

        :param request: The admin request.
        :param obj: The extension.
        :returns: False.
        """
        return False

    def change_view(self, request: HttpRequest, object_id: str, form_url: str = "", extra_context=None):
        """
        Show an extension, with ``console_url``, the link to its page in the web console, in the template context.

        :param request: The admin request.
        :param object_id: The extension's primary key.
        :param form_url: The form's url.
        :param extra_context: More template context.
        :returns: The response.
        """
        extension = Extension.objects.filter(pk=object_id).first()
        if extension:
            console_url = detail_url(extension.slug)
        else:
            console_url = None
        extra_context = {**(extra_context or {}), "console_url": console_url}
        return super().change_view(request, object_id, form_url, extra_context)

    def changelist_view(self, request: HttpRequest, extra_context=None):
        """
        List the extensions, with ``console_url``, the web console's Extensions page, in the template context.

        :param request: The admin request.
        :param extra_context: More template context.
        :returns: The response.
        """
        extra_context = {**(extra_context or {}), "console_url": list_url()}
        return super().changelist_view(request, extra_context)


__all__ = ["ExtensionAdmin"]
