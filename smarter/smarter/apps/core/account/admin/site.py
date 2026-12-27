# pylint: disable=missing-class-docstring,missing-function-docstring,W0613
"""
The Django admin site of the platform, and the base classes that decide who may see and change each row in it.

Django's default admin site shows any staff user whatever their Django permissions allow, and doesn't know about
accounts. On Smarter, a staff user administers one or more accounts and must not see the data of others. This module
therefore provides its own site, and model admin classes that check the owner of each row. Every app registers its
models with them. Django admits only active ``is_staff`` users to the site, so everyone else uses the web console.

**Who may do what**

- **Superusers**: view, add, change and delete the rows of every model, unless a model's admin is read-only.
- **Staff**: view the rows of their own accounts, in models registered with :class:`SmarterCustomerModelAdmin` or
  :class:`SmarterStaffOnlyModelAdmin`. They may change and delete the rows that they have ownership permission for, and
  add none.
- **Anyone else**: no access.

**Model admin classes**

- :class:`SmarterModelAdminMixin`: the behavior that every Smarter model admin shares. It deletes a SAM resource with
  its broker, exports manifests, and keeps lists and forms fast on large tables.
- :class:`SmarterCustomerModelAdmin`: limits staff to the rows of their own accounts.
- :class:`SmarterStaffOnlyModelAdmin`: the same, and checks at every step that the user is staff.
- :class:`SmarterSuperUserOnlyModelAdmin`: limits every operation to superusers.
- :class:`SmarterAutoModelAdmin` and :func:`smarter_auto_model_admin`: a superuser-only admin that is built from a
  model's fields, for models without an admin of their own.
- :class:`LogEntryAdmin`: the read-only audit log of the admin itself, which this module registers.

**Example**

An app limits a model of owned resources to the staff of each account as follows::

    class GuardrailAdmin(SmarterCustomerModelAdmin):
        list_display = ("name", "user_profile", "updated_at")

    smarter_restricted_admin_site.register(Guardrail, GuardrailAdmin)

The list's rows then come from :func:`smarter_scoped_queryset`, and each change or delete is checked with
:func:`smarter_has_ud_permission`.

**Rules**

- Register models on :data:`smarter_restricted_admin_site`, not on Django's ``admin.site``.
- A model that has no owner of its own, such as a child of a resource, isn't limited automatically. Its admin overrides
  ``get_queryset()``.
"""

from typing import Optional

from django.contrib import admin, messages
from django.contrib.admin import widgets
from django.contrib.admin.models import LogEntry
from django.contrib.admin.options import IS_POPUP_VAR
from django.contrib.auth.models import AnonymousUser, User
from django.core.exceptions import FieldDoesNotExist
from django.db import models
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from smarter.__version__ import __version__
from smarter.apps.core.account.models import (
    Account,
    MetaDataWithOwnershipModel,
    UserProfile,
    get_resolved_user,
)
from smarter.apps.core.platform import services
from smarter.apps.core.platform.sam import registry
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)

SITE_HEADER = "Smarter Admin Console v" + __version__
"""The first part of the admin's page header.

:meth:`RestrictedAdminSite.each_context` adds the user's role to it.
"""

RAW_ID_MODELS: tuple[type[models.Model], ...] = (User, UserProfile, Account)
"""
The models to which a form shows a foreign key as an id with a lookup, instead of a dropdown.

Their tables grow with the number of the platform's users, and a dropdown would render every row.
"""

DELETE_ERRORS_ATTRIBUTE = "smarter_admin_delete_errors"
"""The request attribute in which :meth:`SmarterModelAdminMixin.delete_model` stores why a deletion failed."""

AUTO_LIST_DISPLAY_LIMIT = 8
"""The maximum number of columns in the list of a :class:`SmarterAutoModelAdmin`."""

OWNED_RESOURCE_SEARCH_FIELDS = ("name", "description", "user_profile__user__username")
"""The fields that the list of an owned resource searches, unless its admin defines its own ``search_fields``."""

UNSEARCHABLE_FIELD_NAMES = frozenset(
    ("password", "secret", "token", "salt", "code", "handle", "session_key", "digest", "sha256", "version")
)
"""The text fields that :func:`smarter_auto_model_admin` never searches: credentials, hashes and versions."""

UNSEARCHABLE_FIELD_SUFFIXES = ("_key", "_secret", "_token", "_digest", "_hash")
"""The suffixes of the field names that :func:`smarter_auto_model_admin` never searches."""


def smarter_admin_user(request: HttpRequest) -> Optional[User]:
    """
    Return the request's authenticated user.

    An anonymous visitor, e.g. of the admin's login page, gets None without a warning.

    :param request: The admin request.
    :returns: The resolved ``User``, or None if the request has no authenticated user.
    """
    request_user = getattr(request, "user", None)
    if request_user is None:
        return None
    if not request_user.is_authenticated:
        return None
    user = get_resolved_user(request_user)  # type: ignore
    if not isinstance(user, User):
        logger.warning("Unexpected user type: %s", type(user))
        return None
    return user


def smarter_is_staff(request: HttpRequest) -> bool:
    """
    Return whether the request's user is staff or a superuser.

    :param request: The admin request.
    :returns: True for an authenticated user who is staff or a superuser.
    """
    user = get_resolved_user(request.user)  # type: ignore
    if not isinstance(user, User):
        return False
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser or user.is_staff:
        return True
    return False


def smarter_has_ud_permission(request: HttpRequest, obj=None) -> bool:
    """
    Return whether the request's user may update or delete an object.

    A superuser may change any object. Anyone else needs ownership permission for it, which only a resource with an
    owner (:class:`~smarter.apps.core.account.models.MetaDataWithOwnershipModel`) can give, so only superusers may
    change accounts, users and user profiles. If the check itself fails, the error is logged and the answer is False.

    :param request: The admin request.
    :param obj: The object, or None for the list as a whole, which only a superuser may change.
    :returns: True if the user may update and delete the object.
    """
    # First check if the user is authenticated
    if not hasattr(request, "user") or not request.user.is_authenticated:
        return False
    user = request.user
    if not isinstance(user, User):
        logger.warning("Unexpected user: %s", type(user))
        return False
    if user.is_superuser:
        return True

    if isinstance(obj, (Account, User, UserProfile)):
        return False

    try:
        if isinstance(obj, MetaDataWithOwnershipModel):
            return type(obj).objects.with_ownership_permission_for(user=user).filter(pk=obj.pk).exists()
        return False
    # pylint: disable=broad-except
    except Exception as e:
        logger.error("Error checking ownership permission: %s", e)
    return False


def smarter_scoped_queryset(queryset: QuerySet, user: Optional[User]) -> QuerySet:
    """
    Return the rows of a queryset that a user may see in the admin.

    A superuser sees every row. In a model of owned resources, any other user sees the rows that they have ownership
    permission for, which for a staff user are those of their own account. Rows of any other model are returned
    unfiltered, and the model's admin must limit them in its own ``get_queryset()``, e.g. by the owner of a parent
    resource.

    :param queryset: The model admin's queryset.
    :param user: The request's user, or None, who sees no rows.
    :returns: The rows that the user may see.
    """
    if user is None:
        return queryset.none()
    if user.is_superuser:
        return queryset
    model = queryset.model
    if not issubclass(model, MetaDataWithOwnershipModel):
        return queryset
    permitted = model.objects.with_ownership_permission_for(user=user).values("pk")
    return queryset.filter(pk__in=permitted)


def smarter_admin_account_ids(user: User) -> QuerySet:
    """
    Return the ids of the accounts that a user belongs to, which a staff user administers.

    :param user: The user.
    :returns: The ids of the accounts of the user's profiles, as a subquery.
    """
    return UserProfile.objects.filter(user=user).values("account_id")


def smarter_admin_user_ids(user: User) -> QuerySet:
    """
    Return the ids of the users of the accounts that a staff user administers.

    :param user: The staff user.
    :returns: The ids of the users with a profile in any of the accounts, as a subquery.
    """
    return UserProfile.objects.filter(account_id__in=smarter_admin_account_ids(user)).values("user_id")


def smarter_queryset_contains(queryset: QuerySet, obj) -> bool:
    """
    Return whether an object is a row of a queryset.

    :param queryset: The queryset, e.g. a model admin's.
    :param obj: The object.
    :returns: True if ``obj`` is an instance of the queryset's model whose primary key is in it.
    """
    if not isinstance(obj, queryset.model):
        return False
    pk = getattr(obj, "pk", None)
    if pk is None:
        return False
    return queryset.filter(pk=pk).exists()


def smarter_raw_id_fields(model: type[models.Model]) -> tuple[str, ...]:
    """
    Return the foreign keys of a model that a form should show as an id with a lookup.

    :param model: The model.
    :returns: The names of its foreign keys, one-to-one fields and many-to-many fields to a model in
        :data:`RAW_ID_MODELS`.
    """
    names: list[str] = []
    for field in model._meta.get_fields():  # pylint: disable=protected-access
        if not field.concrete:
            continue
        if not field.is_relation:
            continue
        if field.related_model not in RAW_ID_MODELS:
            continue
        names.append(field.name)
    return tuple(names)


def smarter_resource_kind(obj: models.Model) -> Optional[str]:
    """
    Return the SAM kind of a row that is a SAM resource with a broker.

    :param obj: The row.
    :returns: Its kind, e.g. ``Guardrail``, or None if it isn't a SAM resource, or its kind has no broker.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.core.platform.sam.kinds import kind_of_instance

    kind = kind_of_instance(obj)
    if not kind:
        return None
    if registry.get_broker(kind) is None:
        return None
    return kind


def smarter_admin_role(request: HttpRequest) -> str:
    """
    Return the role of the request's user, for the admin console's header.

    :param request: The admin request.
    :returns: ``guest``, ``unknown``, ``superuser``, ``account admin`` (staff), or
        ``customer - <first name> <last name>``.
    """
    user = get_resolved_user(request.user)  # type: ignore
    if isinstance(user, AnonymousUser):
        return "guest"
    if not getattr(user, "is_authenticated", False):
        return "guest"
    if not isinstance(user, User):
        logger.warning("Unexpected user type: %s", type(user))
        return "unknown"
    if user.is_superuser:
        return "superuser"
    if user.is_staff:
        return "account admin"
    first_name = user.first_name or ""
    last_name = user.last_name or ""
    role = "customer - " + first_name + " " + last_name
    return role


class SmarterModelAdminMixin(admin.ModelAdmin):
    """
    The behavior that every Smarter model admin shares, whatever its permissions.

    :class:`SmarterCustomerModelAdmin` and :class:`SmarterSuperUserOnlyModelAdmin` inherit from it and add the
    permission checks. An app's model admin inherits from one of those, not from this class.

    - **Deletion with the broker**: a SAM resource is deleted as ``smarter delete`` does it, so that its caches are
      invalidated and the deletion is journaled. The confirmation page lists the resources that depend on it as
      protected, and refuses the deletion. Rows of other models are deleted as Django deletes them.
    - **Export as manifests**: the list's *Export the selected resources as manifests* action downloads the manifest of
      each resource, as ``smarter describe`` returns it, with the value of a Secret redacted.
    - **Search**: every list of owned resources can be searched by name, description and owner, unless its admin defines
      ``search_fields``.
    - **Large tables**: a list joins the foreign keys that it shows, and a form shows a foreign key to a user, user
      profile or account as an id with a lookup instead of a dropdown of every row.
    """

    def smarter_raw_id_field_names(self) -> tuple[str, ...]:
        """
        Return the foreign keys that the admin's forms show as an id with a lookup.

        :returns: The admin's own ``raw_id_fields``, or those of :func:`smarter_raw_id_fields` if it defines none.
        """
        if self.raw_id_fields:
            return tuple(self.raw_id_fields)
        return smarter_raw_id_fields(self.model)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """
        Return the form field of a foreign key, which for a large table is an id with a lookup instead of a dropdown.

        :param db_field: The model's foreign key.
        :param request: The admin request.
        :param kwargs: The form field's arguments.
        :returns: The form field.
        """
        if "widget" not in kwargs and db_field.name in self.smarter_raw_id_field_names():
            using = kwargs.get("using")
            kwargs["widget"] = widgets.ForeignKeyRawIdWidget(db_field.remote_field, self.admin_site, using=using)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        """
        Return the form field of a many-to-many field, which for a large table is a list of ids with a lookup.

        :param db_field: The model's many-to-many field.
        :param request: The admin request.
        :param kwargs: The form field's arguments.
        :returns: The form field, or None for a field whose intermediary model the admin doesn't show.
        """
        if "widget" not in kwargs and db_field.name in self.smarter_raw_id_field_names():
            using = kwargs.get("using")
            kwargs["widget"] = widgets.ManyToManyRawIdWidget(db_field.remote_field, self.admin_site, using=using)
        return super().formfield_for_manytomany(db_field, request, **kwargs)

    def get_list_select_related(self, request: HttpRequest):
        """
        Return the foreign keys that the list's query joins: those that it shows, unless the admin defines its own.

        By default, Django joins only the non-null foreign keys of a list. A user profile is displayed with its user and
        account, so those are joined too.

        :param request: The admin request.
        :returns: The admin's own ``list_select_related``, or the relations of the list's columns.
        """
        if self.list_select_related:
            return self.list_select_related
        names: list[str] = []
        for name in self.get_list_display(request):
            if not isinstance(name, str):
                continue
            try:
                field = self.model._meta.get_field(name)  # pylint: disable=protected-access
            except FieldDoesNotExist:
                continue
            if not field.concrete:
                continue
            if not (field.many_to_one or field.one_to_one):
                continue
            names.append(name)
            if field.related_model is UserProfile:
                names.append(f"{name}__user")
                names.append(f"{name}__account")
        if not names:
            return False
        return names

    def get_search_fields(self, request: HttpRequest):
        """
        Return the fields that the list searches.

        :param request: The admin request.
        :returns: The admin's own ``search_fields``, or :data:`OWNED_RESOURCE_SEARCH_FIELDS` for a model of owned
            resources, or an empty tuple.
        """
        if self.search_fields:
            return self.search_fields
        if issubclass(self.model, MetaDataWithOwnershipModel):
            return OWNED_RESOURCE_SEARCH_FIELDS
        return ()

    def get_actions(self, request: HttpRequest, *args, **kwargs):
        """
        Return the list's actions, with the export action added for a model whose rows are SAM resources.

        :param request: The admin request.
        :param args: Django's other arguments, if any.
        :param kwargs: Django's other keyword arguments, if any.
        :returns: The admin's actions.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.platform.sam.kinds import model_has_kind

        actions = super().get_actions(request, *args, **kwargs)
        # Django offers no actions in a popup, or when the admin turns them off.
        if self.actions is None:
            return actions
        if IS_POPUP_VAR in request.GET:
            return actions
        if not model_has_kind(self.model):
            return actions
        if not self.has_view_permission(request):
            return actions
        actions["export_manifests"] = self.get_action("export_manifests")
        return actions

    @admin.action(description="Export the selected resources as manifests")
    def export_manifests(self, request: HttpRequest, queryset: QuerySet):
        """
        Return the manifests of the selected resources as a download: one YAML file, or a zip file of several.

        Each manifest is the one that ``smarter describe`` returns to the resource's owner. In the zip file it is saved
        as ``<account number>/<kind>/<name>.yaml``, as in Download My Data. The value of a Secret is redacted. A
        resource without a manifest is left out, and a message on the page names it.

        :param request: The admin request.
        :param queryset: The selected rows.
        :returns: The file, or None, to show the list again, if no resource had a manifest.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.account.data_export.export import (
            ExportResource,
            manifest_file,
            zip_files,
        )

        files = []
        taken: set[str] = set()
        for obj in queryset:
            kind = smarter_resource_kind(obj)
            if kind is None:
                self.message_user(request, f"{obj} has no manifest.", level=messages.WARNING)
                continue
            resource = ExportResource.for_instance(kind, obj)
            exported, error = manifest_file(resource, reader=request.user, taken=taken)  # type: ignore[arg-type]
            if exported is None:
                self.message_user(request, error, level=messages.WARNING)
                continue
            files.append(exported)
        if not files:
            return None
        if len(files) == 1:
            exported = files[0]
            file_name = exported.path.rsplit("/", 1)[-1]
            response = HttpResponse(exported.content, content_type="application/yaml")
            response["Content-Disposition"] = f'attachment; filename="{file_name}"'
            return response
        model_name = slugify(self.model._meta.verbose_name_plural)  # pylint: disable=protected-access
        date = timezone.now().strftime("%Y%m%d")
        folder = f"smarter-{model_name}-{date}"
        content = zip_files(files, folder)
        response = HttpResponse(content, content_type="application/zip")
        response["Content-Disposition"] = f'attachment; filename="{folder}.zip"'
        return response

    def get_deleted_objects(self, objs, request: HttpRequest):
        """
        Return what a deletion would delete, with the resources that depend on a SAM resource listed as protected.

        Django's confirmation page refuses a deletion that has protected objects, so the admin can't delete a resource
        that others depend on. ``smarter delete`` refuses it too.

        :param objs: The rows to delete.
        :param request: The admin request.
        :returns: Django's deleted objects, model count, permissions needed and protected objects, with each dependent
            added to the protected objects.
        """
        deleted_objects, model_count, perms_needed, protected = super().get_deleted_objects(objs, request)
        protected = list(protected)
        reader = smarter_admin_user(request)
        for obj in objs:
            kind = smarter_resource_kind(obj)
            if kind is None:
                continue
            # the dashboard finds a resource's dependents: see smarter.apps.core.platform.services.
            for name in services.dependent_names(kind, obj, reader=reader):
                protected.append(f"{name}, which depends on {kind} {obj}")
        return deleted_objects, model_count, perms_needed, protected

    def delete_model(self, request: HttpRequest, obj) -> None:
        """
        Delete a row: a SAM resource with its broker, and any other row as Django does.

        If the broker doesn't delete the resource, the reason is stored on the request, and :meth:`response_delete`
        shows it.

        :param request: The admin request.
        :param obj: The row.
        """
        kind = smarter_resource_kind(obj)
        if kind is None:
            super().delete_model(request, obj)
            return
        reader = smarter_admin_user(request)
        # the dashboard deletes a resource with its broker: see smarter.apps.core.platform.services.
        error = services.delete_with_broker(kind, obj, reader=reader)
        if error:
            setattr(request, DELETE_ERRORS_ATTRIBUTE, [f"{kind} {obj} was not deleted: {error}"])

    def delete_queryset(self, request: HttpRequest, queryset: QuerySet) -> None:
        """
        Delete the rows selected in the list: each SAM resource with its broker, and the others as Django does.

        If a broker doesn't delete its resource, a message on the page gives the reason.

        :param request: The admin request.
        :param queryset: The selected rows.
        """
        reader = smarter_admin_user(request)
        other_pks = []
        for obj in queryset:
            kind = smarter_resource_kind(obj)
            if kind is None:
                other_pks.append(obj.pk)
                continue
            # the dashboard deletes a resource with its broker: see smarter.apps.core.platform.services.
            error = services.delete_with_broker(kind, obj, reader=reader)
            if error:
                self.message_user(request, f"{kind} {obj} was not deleted: {error}", level=messages.ERROR)
        if other_pks:
            super().delete_queryset(request, queryset.model._default_manager.filter(pk__in=other_pks))

    def response_delete(self, request: HttpRequest, obj_display, obj_id):
        """
        Return the response to a deletion, which reports the reason if the broker didn't delete the resource.

        :param request: The admin request.
        :param obj_display: The row's string form.
        :param obj_id: The row's primary key.
        :returns: Django's response, or a redirect to the list with the error.
        """
        errors = getattr(request, DELETE_ERRORS_ATTRIBUTE, None)
        if not errors:
            return super().response_delete(request, obj_display, obj_id)
        for error in errors:
            self.message_user(request, error, level=messages.ERROR)
        opts = self.model._meta  # pylint: disable=protected-access
        changelist_url = reverse(f"{self.admin_site.name}:{opts.app_label}_{opts.model_name}_changelist")
        return HttpResponseRedirect(changelist_url)


class SmarterCustomerModelAdmin(SmarterModelAdminMixin):
    """
    The base class of the admin of an account's resources, which limits staff to the rows of their own accounts.

    An app inherits from it to let account administrators manage a model's rows in the admin. Superusers have every
    permission. For staff:

    - **List**: shows the rows of :meth:`get_queryset`. For a model of owned resources, those are the rows that the user
      has ownership permission for (:func:`smarter_scoped_queryset`). The admin of any other model must override
      ``get_queryset()``, e.g. to filter by the owner of a parent resource.
    - **View**: any row in the list.
    - **Change and delete**: rows that the user has ownership permission for (:func:`smarter_has_ud_permission`).
    - **Add**: not allowed. Users create resources with manifests or in the web console.

    Use :class:`SmarterStaffOnlyModelAdmin` for sensitive rows, and :class:`SmarterSuperUserOnlyModelAdmin` for data
    that doesn't belong to an account.
    """

    def get_queryset(self, request: HttpRequest):
        """
        Return the rows that the request's user may see.

        :param request: The admin request.
        :returns: The rows, scoped by :func:`smarter_scoped_queryset`.
        """
        queryset = super().get_queryset(request)
        user = smarter_admin_user(request)
        return smarter_scoped_queryset(queryset, user)

    def has_module_permission(self, request: HttpRequest) -> bool:
        """
        Return whether the admin's index shows the model: it does for any authenticated user whom the site admits.

        An anonymous visitor, e.g. of the admin's login page, gets False without a warning in the log.

        :param request: The admin request.
        :returns: True if the request's resolved user is an authenticated User.
        """
        user = smarter_admin_user(request)
        return user is not None

    def has_view_permission(self, request: HttpRequest, obj=None):
        """
        Return whether the user may view the list, or a row of it.

        :param request: The admin request.
        :param obj: The row, or None for the list.
        :returns: True for a superuser. For any other authenticated user, True for the list, and for a row that is in
            it.
        """
        user = smarter_admin_user(request)
        if user is None:
            return False
        if user.is_superuser:
            return True
        if obj is None:
            return True
        queryset = self.get_queryset(request)
        return smarter_queryset_contains(queryset, obj)

    def has_add_permission(self, request: HttpRequest, obj=None) -> bool:
        """
        Return whether the user may add a row: only a superuser may, because resources are created with manifests.

        :param request: The admin request.
        :param obj: The parent row of an inline, or None.
        :returns: True for a superuser.
        """
        user = smarter_admin_user(request)
        if user is None:
            return False
        return user.is_superuser

    def has_change_permission(self, request: HttpRequest, obj=None) -> bool:
        """
        Return whether the user may change a row, which requires ownership permission.

        :param request: The admin request.
        :param obj: The row, or None for the list, which only a superuser may change.
        :returns: The result of :func:`smarter_has_ud_permission`.
        """
        return smarter_has_ud_permission(request, obj)

    def has_delete_permission(self, request: HttpRequest, obj=None) -> bool:
        """
        Return whether the user may delete a row, which requires ownership permission.

        :param request: The admin request.
        :param obj: The row, or None for the list's delete action, which only a superuser may use.
        :returns: The result of :func:`smarter_has_ud_permission`.
        """
        return smarter_has_ud_permission(request, obj)


class SmarterStaffOnlyModelAdmin(SmarterCustomerModelAdmin):
    """
    The base class of the admin of sensitive account data, which checks at every step that the user is staff.

    It gives the same access as :class:`SmarterCustomerModelAdmin`. The admin site already admits only staff, and this
    class checks it again, so that a mistake in the site's own check wouldn't expose the data. Use it for models whose
    rows only an account's administrators may see, such as account contacts and api keys.
    """

    def has_module_permission(self, request: HttpRequest) -> bool:
        """
        Return whether the admin's index shows the model: it does for staff and superusers.

        :param request: The admin request.
        :returns: The result of :func:`smarter_is_staff`.
        """
        return smarter_is_staff(request)

    def has_view_permission(self, request: HttpRequest, obj=None):
        """
        Return whether a staff user may view the list, or a row of it.

        :param request: The admin request.
        :param obj: The row, or None for the list.
        :returns: True if the user is staff and :meth:`SmarterCustomerModelAdmin.has_view_permission` agrees.
        """
        if not smarter_is_staff(request):
            return False
        return super().has_view_permission(request, obj)

    def has_change_permission(self, request: HttpRequest, obj=None) -> bool:
        """
        Return whether a staff user may change a row, which requires ownership permission.

        :param request: The admin request.
        :param obj: The row, or None for the list, which only a superuser may change.
        :returns: True if the user is staff and has the permission.
        """
        if not smarter_is_staff(request):
            return False
        return smarter_has_ud_permission(request, obj)

    def has_delete_permission(self, request: HttpRequest, obj=None) -> bool:
        """
        Return whether a staff user may delete a row, which requires ownership permission.

        :param request: The admin request.
        :param obj: The row, or None for the list's delete action, which only a superuser may use.
        :returns: True if the user is staff and has the permission.
        """
        if not smarter_is_staff(request):
            return False
        return smarter_has_ud_permission(request, obj)


class SmarterSuperUserOnlyModelAdmin(SmarterModelAdminMixin):
    """
    The base class of the admin of platform-wide data, which only superusers may open.

    An app inherits from it for a model whose rows belong to no account, such as LLM prices, or can't be matched with
    one, such as charges, which have only a resource locator. A superuser may view, add, change and delete every row,
    and any other user is refused each of these. To make a model read-only, a subclass also overrides the add, change
    and delete permissions, as :class:`LogEntryAdmin` does.
    """

    def has_module_permission(self, request: HttpRequest) -> bool:
        """
        Return whether the admin's index shows the model: it does only for superusers.

        :param request: The admin request.
        :returns: True for an authenticated superuser.
        """
        if not request.user.is_authenticated:
            return False
        return request.user.is_superuser  # type: ignore

    def has_view_permission(self, request: HttpRequest, obj=None):
        """
        Return whether the user may view the list, or a row of it: only a superuser may.

        :param request: The admin request.
        :param obj: The row, or None for the list. It doesn't affect the result.
        :returns: True for a superuser.
        """
        user = get_resolved_user(request.user)  # type: ignore
        if not isinstance(user, User):
            logger.warning("Unexpected user type: %s", type(user))
            return False
        return user.is_superuser

    def has_add_permission(self, request: HttpRequest, obj=None) -> bool:
        """
        Return whether the user may add a row: only a superuser may.

        :param request: The admin request.
        :param obj: The parent row of an inline, or None. It doesn't affect the result.
        :returns: True for a superuser.
        """
        user = get_resolved_user(request.user)  # type: ignore
        if not isinstance(user, User):
            logger.warning("Unexpected user type: %s", type(user))
            return False
        return user.is_superuser

    def has_change_permission(self, request: HttpRequest, obj=None) -> bool:
        """
        Return whether the user may change a row: only a superuser may.

        :param request: The admin request.
        :param obj: The row, or None for the list. It doesn't affect the result.
        :returns: True for a superuser.
        """
        user = get_resolved_user(request.user)  # type: ignore
        if not isinstance(user, User):
            logger.warning("Unexpected user type: %s", type(user))
            return False
        return user.is_superuser

    def has_delete_permission(self, request: HttpRequest, obj=None) -> bool:
        """
        Return whether the user may delete a row: only a superuser may.

        :param request: The admin request.
        :param obj: The row, or None for the list's delete action. It doesn't affect the result.
        :returns: True for a superuser.
        """
        user = get_resolved_user(request.user)  # type: ignore
        if not isinstance(user, User):
            logger.warning("Unexpected user type: %s", type(user))
            return False
        return user.is_superuser


class SmarterAutoModelAdmin(SmarterSuperUserOnlyModelAdmin):
    """
    The base class of the superuser-only admins that :func:`smarter_auto_model_admin` builds from a model's fields.

    :mod:`smarter.urls.console` registers one for each model that has no admin of its own, e.g. a third-party app's, so
    that a superuser can inspect every table. The class adds nothing to :class:`SmarterSuperUserOnlyModelAdmin`. It
    distinguishes the generated admins from those that an app defines.
    """


def smarter_auto_search_field(field: models.Field) -> Optional[str]:
    """
    Return the search field of a model field in a generated admin, or None if the list doesn't search the field.

    A short text field without choices is searched, unless it holds a credential, a hash or a version (see
    :data:`UNSEARCHABLE_FIELD_NAMES` and :data:`UNSEARCHABLE_FIELD_SUFFIXES`). A foreign key is searched by the related
    row's ``name``, or else by its ``username``, if it has either.

    :param field: A concrete field of the model.
    :returns: The search field, e.g. ``title`` or ``user__username``, or None.
    """
    if field.is_relation:
        related_model = field.related_model
        if not isinstance(related_model, type):
            return None
        related_names = [related.name for related in related_model._meta.concrete_fields]  # pylint: disable=W0212
        if "name" in related_names:
            return f"{field.name}__name"
        if "username" in related_names:
            return f"{field.name}__username"
        return None
    if not isinstance(field, models.CharField):
        return None
    if field.choices:
        return None
    if field.name in UNSEARCHABLE_FIELD_NAMES:
        return None
    if field.name.endswith(UNSEARCHABLE_FIELD_SUFFIXES):
        return None
    return field.name


def smarter_auto_model_admin(model: type[models.Model]) -> type[SmarterAutoModelAdmin]:
    """
    Return a :class:`SmarterAutoModelAdmin` for a model, whose list is built from the model's fields.

    Its list shows up to :data:`AUTO_LIST_DISPLAY_LIMIT` of the model's short fields, filters by its boolean and
    choice fields, searches the fields that :func:`smarter_auto_search_field` returns, and has a date hierarchy of
    ``created_at``. Its timestamps are read-only.

    :param model: The model.
    :returns: A subclass of :class:`SmarterAutoModelAdmin`, with the model's options as its class attributes.
    """
    list_display: list[str] = []
    list_filter: list[str] = []
    search_fields: list[str] = []
    readonly_fields: list[str] = []
    field_names: list[str] = []
    for field in model._meta.concrete_fields:  # pylint: disable=protected-access
        field_names.append(field.name)
        is_long = isinstance(field, (models.TextField, models.JSONField, models.BinaryField))
        if not is_long and len(list_display) < AUTO_LIST_DISPLAY_LIMIT:
            list_display.append(field.name)
        if isinstance(field, models.BooleanField) or field.choices:
            list_filter.append(field.name)
        search_field = smarter_auto_search_field(field)
        if search_field:
            search_fields.append(search_field)
        if field.name in ("created_at", "updated_at"):
            readonly_fields.append(field.name)
    if not list_display:
        list_display = ["__str__"]
    date_hierarchy = None
    if "created_at" in field_names:
        date_hierarchy = "created_at"
    attributes = {
        "__module__": __name__,
        "__doc__": f"The admin of {model.__name__}, built from its fields.",
        "list_display": list_display,
        "list_filter": list_filter,
        "search_fields": search_fields,
        "readonly_fields": readonly_fields,
        "date_hierarchy": date_hierarchy,
    }
    admin_class = type(f"{model.__name__}AutoAdmin", (SmarterAutoModelAdmin,), attributes)
    return admin_class


class RestrictedAdminSite(admin.AdminSite):
    """
    The admin site that serves the platform's admin pages, whose header shows the version and the user's role.

    The project has one instance, :data:`smarter_restricted_admin_site`, on which every app registers its models. The
    site itself inherits Django's rule that only active staff may sign in. The restrictions by account come from the
    model admin classes of this module, so a model that is registered with Django's plain ``ModelAdmin`` isn't limited
    to the user's account.

    Concurrent requests share the instance. :meth:`each_context` therefore computes the header for each request and
    never stores it on the site.
    """

    site_header = SITE_HEADER

    def has_all_permission(self, request):
        """
        Return whether the request's user is authenticated.

        :param request: The admin request.
        :returns: True if the user is authenticated.
        """
        return request.user.is_authenticated

    def each_context(self, request: HttpRequest):
        """
        Return the template context of an admin page, whose header includes the role of the request's user.

        The header is computed for each request and stored in the request's context only, because concurrent requests
        share the site object.

        :param request: The admin request.
        :returns: The template context of every admin page.
        """
        context = super().each_context(request)
        role = smarter_admin_role(request)
        context["site_header"] = SITE_HEADER + " (" + role + ")"
        return context


# Register the custom admin site
smarter_restricted_admin_site = RestrictedAdminSite(name="restricted_admin_site")


class LogEntryAdmin(SmarterSuperUserOnlyModelAdmin):
    """
    The read-only admin page of Django's :class:`~django.contrib.admin.models.LogEntry`, the admin's audit log.

    Django writes an entry for each row that is added, changed or deleted in the admin: who did it, when, to which row,
    and what changed. Superusers search the log to find out who changed a row. Changes made with manifests aren't in it,
    because the Smarter Journal records those.

    Entries can't be added, changed or deleted here, because the log is an audit trail.
    """

    list_display = ["action_time", "user", "content_type", "object_repr", "action_flag", "change_message"]
    list_filter = ["action_flag", "content_type"]
    search_fields = ["object_repr", "change_message", "user__username"]
    date_hierarchy = "action_time"
    ordering = ["-action_time"]

    def get_readonly_fields(self, request, obj=None):
        """
        Return every field of the model, so that the whole form is read-only.

        :param request: The admin request.
        :param obj: The entry, or None.
        :returns: The names of the fields.
        """
        return [field.name for field in LogEntry._meta.fields]  # pylint: disable=protected-access

    def has_add_permission(self, request: HttpRequest, obj=None) -> bool:
        """
        Return False: Django writes the entries.

        :param request: The admin request.
        :param obj: Unused.
        :returns: False.
        """
        return False

    def has_change_permission(self, request: HttpRequest, obj=None) -> bool:
        """
        Return False: the log is an audit trail, so an entry can't be changed.

        :param request: The admin request.
        :param obj: The entry, or None.
        :returns: False.
        """
        return False

    def has_delete_permission(self, request: HttpRequest, obj=None) -> bool:
        """
        Return False: the log is an audit trail, so an entry can't be deleted.

        :param request: The admin request.
        :param obj: The entry, or None.
        :returns: False.
        """
        return False


smarter_restricted_admin_site.register(LogEntry, LogEntryAdmin)
