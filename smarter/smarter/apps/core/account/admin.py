# pylint: disable=C0115,W0212
"""Account admin."""

from typing import Optional

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.core.exceptions import FieldError
from django.db.models import QuerySet
from django.http.request import HttpRequest

from smarter.apps.core.account.admin_site import (
    SmarterStaffOnlyModelAdmin,
    SmarterSuperUserOnlyModelAdmin,
    smarter_admin_account_ids,
    smarter_admin_user,
    smarter_is_staff,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user
from smarter.lib import logging

from .models import (
    Account,
    AccountContact,
    AggregatedCharges,
    Budget,
    Charge,
    DataExport,
    LLMPrices,
    LLMPriceSource,
    ResourceConstraint,
    ResourceLock,
    UserProfile,
)

logger = logging.getSmarterLogger(__name__)


def _user_role_name(user_profile: UserProfile) -> str:
    """
    Name the role of a user profile's user, for logging.

    :param user_profile: The user profile whose user's role is named.
    :returns: ``"superuser"``, ``"staff"`` or ``"customer"``.
    """
    if user_profile.user.is_superuser:
        return "superuser"
    if user_profile.user.is_staff:
        return "staff"
    return "customer"


def _filter_queryset_for_staff(
    user_profile: UserProfile,
    qs: QuerySet,
    user_profile_filter: Optional[str],
) -> QuerySet:
    """
    Filter a queryset for a staff user: the objects that the user's profile owns.

    :param user_profile: The staff user's profile.
    :param qs: The queryset to filter.
    :param user_profile_filter: The name of the queryset's field that holds the owner's user profile.
    :returns: The filtered queryset, or an empty one when it cannot be filtered.
    """
    logger.debug(
        "User %s is staff, filtering queryset for account %s",
        user_profile.user,
        user_profile.account,
    )
    try:
        if user_profile_filter is not None:
            return qs.filter(**{user_profile_filter: user_profile})
        else:
            logger.error("user_profile_filter is None, cannot filter queryset")
            return qs.none()
    except FieldError as e:
        logger.error("Error filtering queryset for staff user %s: %s", user_profile.user, e)
        return qs.none()


def _owned_queryset(user_profile: UserProfile, qs: QuerySet, user_profile_filter: str) -> QuerySet:
    """
    Select the objects of a queryset that a user's profile owns.

    :param user_profile: The user's profile.
    :param qs: The queryset to filter.
    :param user_profile_filter: The name of the queryset's field that holds the owner's user profile.
    :returns: The owned objects, or an empty queryset when the field does not exist.
    """
    try:
        qs_owned = qs.filter(**{user_profile_filter: user_profile})
        logger.debug(
            "User %s owns %d objects in the queryset",
            user_profile.user,
            qs_owned.count(),
        )
    except FieldError as e:
        logger.error("Error filtering queryset for owned objects for user %s: %s", user_profile.user, e)
        qs_owned = qs.none()
    return qs_owned


def _shared_queryset(
    user_profile: UserProfile,
    admin_profile: UserProfile,
    qs: QuerySet,
    user_profile_filter: str,
) -> QuerySet:
    """
    Select the objects of a queryset that are shared with a user: those that the account's admin owns.

    :param user_profile: The user's profile.
    :param admin_profile: The user profile of the account's admin.
    :param qs: The queryset to filter.
    :param user_profile_filter: The name of the queryset's field that holds the owner's user profile.
    :returns: The shared objects, or an empty queryset when the field does not exist.
    """
    try:
        qs_shared = qs.filter(**{user_profile_filter: admin_profile})
        logger.debug(
            "User %s has %d shared objects in the queryset",
            user_profile.user,
            qs_shared.count(),
        )
    except FieldError as e:
        logger.error("Error filtering queryset for shared objects for user %s: %s", user_profile.user, e)
        qs_shared = qs.none()
    return qs_shared


def _filter_queryset_for_customer(
    user_profile: UserProfile,
    qs: QuerySet,
    account_filter,
    user_profile_filter: Optional[str],
) -> QuerySet:
    """
    Filter a queryset for a customer: the objects the user owns, plus those that the account's admin owns.

    :param user_profile: The customer's profile.
    :param qs: The queryset to filter.
    :param account_filter: The name of the queryset's field that holds the account, or None to skip that filter.
    :param user_profile_filter: The name of the queryset's field that holds the owner's user profile.
    :returns: The owned and the shared objects, combined.
    """
    logger.debug(
        "User %s is customer, filtering queryset for owned and shared objects",
        user_profile.user,
    )
    admin_user = UserProfile.admin_for_account(account=user_profile.account)
    admin_profile = UserProfile.get_cached_object(user=admin_user)  # type: ignore
    if not user_profile_filter:
        logger.debug(
            "No user_profile_filter provided, filtering queryset based on account affiliation for user %s",
            user_profile.user,
        )
        return qs.filter(**{user_profile_filter: user_profile}) if user_profile_filter is not None else qs.none()

    qs_owned = _owned_queryset(user_profile, qs, user_profile_filter)
    qs_shared = _shared_queryset(user_profile, admin_profile, qs, user_profile_filter)  # type: ignore

    if account_filter:
        try:
            qs_owned = qs_owned.filter(**{account_filter: user_profile.cached_account})  # type: ignore
            qs_shared = qs_shared.filter(**{account_filter: user_profile.cached_account})  # type: ignore
            logger.debug(
                "After applying account filter, user %s has %d owned and %d shared objects in the queryset",
                user_profile.user,
                qs_owned.count(),
                qs_shared.count(),
            )
        except FieldError as e:
            logger.error("Error applying account filter for user %s: %s", user_profile.user, e)
            return qs.none()

    logger.debug(
        "Returning combined queryset with %d owned and %d shared objects for user %s",
        qs_owned.count(),
        qs_shared.count(),
        user_profile.user,
    )
    return qs_owned | qs_shared


def smarter_filter_queryset_for_user_profile(
    user_profile: UserProfile,
    qs: QuerySet,
    account_filter=None,
    user_profile_filter: Optional[str] = "user_profile",
) -> QuerySet:
    """
    Helper method to filter a queryset based on the user's role and ownership of the objects in the queryset.

    Queryset is assumed to have a user_profile field that is a foreign key to the UserProfile model.

    FIX NOTE: refactor this to use SmarterQuerySetWithPermissions()

    .. warning::

        This function only works for models that inherit from
        smarter.apps.core.account.models.MetaDataWithOwnershipModel
    """
    # 1.) no user_profile, no queryset. This is checked first: the logging below reads user_profile.user.
    if not user_profile:
        logger.debug(
            "No user profile, returning empty queryset",
        )
        return qs.none()
    role = _user_role_name(user_profile)
    logger.debug(
        "Filtering queryset for user %s with role %s",
        user_profile.user,
        role,
    )

    # 2.) if the user is a superuser, return all llmclients.
    if user_profile.user.is_superuser:
        logger.debug(
            "User %s is superuser, returning unfiltered queryset",
            user_profile.user,
        )
        return qs

    # 3.) if user is staff then select all llmclients for the account of the user.
    if user_profile.user.is_staff:
        return _filter_queryset_for_staff(user_profile, qs, user_profile_filter)

    # 4.) if the user is a Customer then select all llmclients owned by the
    # user + all llmclients shared with the user which are llmclients owned
    # by an admin user of the account (could be more than one).
    return _filter_queryset_for_customer(user_profile, qs, account_filter, user_profile_filter)


# @admin.register(Account)
class AccountAdmin(SmarterStaffOnlyModelAdmin):
    """Account model admin."""

    model = Account

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = ("company_name", "account_number", "created_at", "updated_at")
    search_fields = ("company_name", "account_number")

    def get_readonly_fields(self, request, obj=None):
        """
        Make an existing account's number read-only, for superusers too: it never changes.

        :param request: The admin request.
        :param obj: The account, or None for a new one, which may be given a number.
        :returns: The fields' names.
        """
        readonly_fields = super().get_readonly_fields(request, obj)
        if obj is None:
            return readonly_fields
        return (*readonly_fields, "account_number")

    def get_queryset(self, request: HttpRequest):
        """
        Return every account for a superuser, and a staff user's own accounts for them.

        :param request: The admin request.
        :returns: The accounts.
        """
        qs = super().get_queryset(request)
        user = smarter_admin_user(request)
        if user is None:
            return qs.none()
        if user.is_superuser:
            return qs
        return qs.filter(pk__in=smarter_admin_account_ids(user))


# @admin.register(AccountContact)
class AccountContactAdmin(SmarterStaffOnlyModelAdmin):
    """AccountContact model admin."""

    model = AccountContact
    search_fields = ("first_name", "last_name", "email", "account__company_name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = ("account", "first_name", "last_name", "email", "phone", "is_primary")

    def get_queryset(self, request: HttpRequest):
        """
        Return every contact for a superuser, and the contacts of a staff user's own accounts for them.

        :param request: The admin request.
        :returns: The contacts.
        """
        qs = super().get_queryset(request)
        user = smarter_admin_user(request)
        if user is None:
            return qs.none()
        if user.is_superuser:
            return qs
        return qs.filter(account_id__in=smarter_admin_account_ids(user))


class ResourceConstraintInline(admin.TabularInline):
    """The resources that a budget is attached to."""

    model = ResourceConstraint
    extra = 0
    fields = ("resource_locator", "is_active", "start_date", "warned_at", "exceeded_at")
    readonly_fields = ("warned_at", "exceeded_at")


class BudgetAdmin(SmarterSuperUserOnlyModelAdmin):
    """Budget model admin."""

    model = Budget
    search_fields = ("name", "description")
    inlines = [ResourceConstraintInline]

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = (
        "name",
        "unit",
        "period",
        "periodic_limit",
        "absolute_limit",
        "duration",
        "action",
        "warning_threshold",
    )

    def get_queryset(self, request: HttpRequest):
        """
        Return the rows that the request's user may see in the admin.

        :param request: The admin request.
        :returns: The queryset, filtered by :func:`smarter_filter_queryset_for_user_profile`.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        return smarter_filter_queryset_for_user_profile(
            user_profile=UserProfile.get_cached_object(user=user) if user else None,  # type: ignore
            qs=qs,
        )


class ResourceConstraintAdmin(SmarterSuperUserOnlyModelAdmin):
    """ResourceConstraint model admin."""

    model = ResourceConstraint

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = ("resource_locator", "budget", "is_active", "start_date", "warned_at", "exceeded_at")
    list_filter = ("is_active", "budget")
    search_fields = ("resource_locator",)

    def get_queryset(self, request: HttpRequest):
        """
        Return the rows that the request's user may see in the admin.

        :param request: The admin request.
        :returns: The queryset, filtered by :func:`smarter_filter_queryset_for_user_profile`.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        return smarter_filter_queryset_for_user_profile(
            user_profile=UserProfile.get_cached_object(user=user) if user else None,  # type: ignore
            qs=qs,
        )


class DataExportAdmin(SmarterSuperUserOnlyModelAdmin):
    """
    DataExport model admin: who downloaded their data, and when.

    Read-only, because the Celery task :func:`smarter.apps.core.account.tasks.data_exports.create_data_export` writes it.
    """

    model = DataExport

    list_display = ("user", "status", "step", "manifest_count", "failed_count", "size_bytes", "created_at")
    list_filter = ("status",)
    search_fields = ("user__username", "user__email")
    date_hierarchy = "created_at"

    def get_readonly_fields(self, request, obj=None):
        """
        Make every field read-only.

        :param request: The admin request.
        :param obj: The export, or None.
        :returns: Every field's name.
        """
        return [field.name for field in self.model._meta.fields]  # pylint: disable=protected-access

    def has_add_permission(self, request: HttpRequest, obj=None) -> bool:
        """
        Refuse to add exports in the admin: users start them from the user menu.

        :param request: The admin request.
        :param obj: The object, unused, as in the base class.
        :returns: False.
        """
        return False


class ResourceLockAdmin(SmarterSuperUserOnlyModelAdmin):
    """ResourceLock model admin."""

    model = ResourceLock

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = ("resource_locator", "resource_constraint", "expiration_date", "reason")
    search_fields = ("resource_locator",)

    def get_queryset(self, request: HttpRequest):
        """
        Return the rows that the request's user may see in the admin.

        :param request: The admin request.
        :returns: The queryset, filtered by :func:`smarter_filter_queryset_for_user_profile`.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        return smarter_filter_queryset_for_user_profile(
            user_profile=UserProfile.get_cached_object(user=user) if user else None,  # type: ignore
            qs=qs,
        )


class ChargeAdmin(SmarterSuperUserOnlyModelAdmin):
    """
    Charge model admin, read-only.

    A charge has a resource locator, not an owner, so it can't be scoped to an account: only superusers see
    charges here. An account's users see theirs in the web console.
    """

    model = Charge

    def get_readonly_fields(self, request, obj=None):
        """
        Make every field read-only: rows are written by the platform, never in the admin.

        :param request: The admin request.
        :param obj: The row being viewed, or None.
        :returns: The names of all of the model's fields.
        """
        # pylint: disable=protected-access
        return [field.name for field in self.model._meta.fields]

    def has_add_permission(self, request, obj=None):
        """
        Refuse to add rows in the admin.

        :param request: The admin request.
        :param obj: Unused.
        :returns: False.
        """
        return False

    def has_change_permission(self, request, obj=None):
        """
        Refuse to change rows in the admin.

        :param request: The admin request.
        :param obj: The row, or None.
        :returns: False.
        """
        return False

    def has_delete_permission(self, request, obj=None):
        """
        Refuse to delete rows in the admin.

        :param request: The admin request.
        :param obj: The row, or None.
        :returns: False.
        """
        return False

    list_display = (
        "created_at",
        "resource_locator",
        "charge_type",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
    )

    date_hierarchy = "created_at"
    list_filter = ("charge_type",)
    search_fields = ("resource_locator",)


class LLMPricesAdmin(SmarterSuperUserOnlyModelAdmin):
    """
    LLMPrices model admin, for superusers: the platform's prices are the same for every account.

    A price that a person changes here becomes theirs (:attr:`LLMPriceSource.HUMAN`), and the Smarter
    LLM Price Checker never changes it again. To hand a price back to the checker, choose its source
    and give it the provider's pricing page.
    """

    model = LLMPrices
    list_display = (
        "provider",
        "model",
        "charge_type",
        "price",
        "input_price",
        "output_price",
        "source",
        "checked_at",
        "updated_at",
    )
    list_filter = ("source", "provider", "charge_type")
    search_fields = ("provider", "model")
    readonly_fields = (
        "checked_at",
        "created_at",
        "updated_at",
    )

    def save_model(self, request, obj, form, change):
        """
        Save a price, as a person's when its price changed, unless the person also chose its source.

        :param request: The admin request.
        :param obj: The price.
        :param form: The admin form.
        :param change: True when the price already existed.
        """
        price_fields = {"price", "input_price", "output_price"}
        changed_fields = set(form.changed_data)
        price_changed = bool(price_fields & changed_fields)
        if price_changed and "source" not in changed_fields:
            obj.source = LLMPriceSource.HUMAN
        super().save_model(request, obj, form, change)


class AggregatedChargesAdmin(SmarterSuperUserOnlyModelAdmin):
    """AggregatedCharges model admin, read-only, for superusers, as :class:`ChargeAdmin` is."""

    model = AggregatedCharges

    def get_readonly_fields(self, request, obj=None):
        """
        Make every field read-only: rows are written by the platform, never in the admin.

        :param request: The admin request.
        :param obj: The row being viewed, or None.
        :returns: The names of all of the model's fields.
        """
        # pylint: disable=protected-access
        return [field.name for field in self.model._meta.fields]

    def has_add_permission(self, request, obj=None):
        """
        Refuse to add rows in the admin.

        :param request: The admin request.
        :param obj: Unused.
        :returns: False.
        """
        return False

    def has_change_permission(self, request, obj=None):
        """
        Refuse to change rows in the admin.

        :param request: The admin request.
        :param obj: The row, or None.
        :returns: False.
        """
        return False

    def has_delete_permission(self, request, obj=None):
        """
        Refuse to delete rows in the admin.

        :param request: The admin request.
        :param obj: The row, or None.
        :returns: False.
        """
        return False

    list_display = (
        "year",
        "month",
        "day",
        "hour",
        "resource_locator",
        "records",
        "charge_type",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "total_cost",
    )
    list_filter = ("charge_type", "year", "month")
    search_fields = ("resource_locator",)


class RestrictedUserAdmin(UserAdmin):
    """
    Custom User admin that restricts access to users based on their account.

    - Superusers can see and edit all users
    - Staff users can see and edit users within their own account.
    - Non-staff users cannot see or edit any users.
    """

    list_display = (
        "profile_account",
        "username",
        "email",
        "first_name",
        "last_name",
        "is_superuser",
        "is_staff",
        "is_active",
        "date_joined",
        "last_login",
    )

    def has_add_permission(self, request) -> bool:
        """Force all adds to the manage.py command, because this adds UserProfile and sends the welcome email."""
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        """
        Prevent deletion for non-superusers.

        :param request: The admin request.
        :param obj: The User to delete, or None.
        :returns: True only for an authenticated superuser.
        """
        if not hasattr(request, "user") or not request.user.is_authenticated:
            return False
        if not isinstance(request.user, User):
            logger.warning("Unexpected user type in RestrictedUserAdmin.has_delete_permission: %s", type(request.user))
            return False
        if request.user.is_superuser:
            return True
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        """
        Allow change permissions for superusers and to staff users if they are changing a user within their own account.

        :param request: The admin request.
        :param obj: The User to change, or None. A staff user without an obj may not change anything.
        :returns: True for a superuser, or for a staff user whose account is ``obj``'s account.
        """
        if not hasattr(request, "user"):
            return False
        if not isinstance(request.user, User):
            logger.warning("Unexpected user type in RestrictedUserAdmin.has_change_permission: %s", type(request.user))
            return False
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        if request.user.is_staff:
            return self._staff_user_shares_account(request.user, obj)
        return False

    def _staff_user_shares_account(self, staff_user: User, obj: Optional[User]) -> bool:
        """
        Decide whether a staff user and the User being changed belong to the same account.

        :param staff_user: The staff user who makes the request.
        :param obj: The User to change, or None.
        :returns: True if both users have a profile and the profiles' accounts are the same.
        """
        try:
            if not obj:
                return False
            user_profile = UserProfile.get_cached_object(user=staff_user)  # type: ignore
            if not user_profile:
                return False
            obj_user_profile = UserProfile.get_cached_object(user=obj)  # type: ignore
            if not obj_user_profile:
                return False
            if user_profile.cached_account == obj_user_profile.cached_account:
                return True
            return False
        except UserProfile.DoesNotExist:
            return False

    def has_module_permission(self, request: HttpRequest) -> bool:
        """
        Show the Users module to staff users only.

        :param request: The admin request.
        :returns: True if :func:`~smarter.apps.core.account.admin_site.smarter_is_staff` accepts the request.
        """
        return smarter_is_staff(request)  # type: ignore

    @admin.display(description="Account")
    def profile_account(self, obj) -> Optional[Account]:
        """Custom method to display the account associated with the user's profile."""
        userprofile = UserProfile.get_cached_object(user=obj)
        if userprofile:
            return userprofile.account
        return None

    def get_queryset(self, request):
        """Customize the queryset based on whether the user is_staff or is_superuser."""
        qs = super().get_queryset(request)
        user = get_resolved_user(request.user)
        if not smarter_is_staff(request):  # type: ignore
            return qs.none()
        if not user:
            return qs.none()
        if user and user.is_superuser:
            return qs
        if user.is_staff:
            user_profile = UserProfile.get_cached_object(user=user)  # type: ignore
            if not user_profile:
                return qs.none()
            return qs.filter(
                id__in=UserProfile.objects.filter(account=user_profile.cached_account).values_list("user_id", flat=True)
            )
        # For non-staff users, return an empty queryset to prevent access to any user records.
        return qs.none()

    def get_readonly_fields(self, request, obj=None):
        """
        Return the fields that the request user may not change.

        :param request: The admin request.
        :param obj: The User being viewed, or None.
        :returns: For a superuser, the username and dates; for a staff user, also ``is_superuser`` and
            ``is_staff``; for anyone else, every field.
        """
        user = get_resolved_user(request.user)
        if not user:
            return [field.name for field in self.model._meta.fields]
        if user.is_superuser:
            return ("username", "last_login", "date_joined")
        if user.is_staff:
            return ("username", "last_login", "date_joined", "is_superuser", "is_staff")
        # For non-staff users, make all fields read-only to prevent any modifications.
        return [field.name for field in self.model._meta.fields]


class RestrictedUserProfileAdmin(SmarterSuperUserOnlyModelAdmin):
    """
    Custom UserProfile admin that restricts access to users based on their account.

    - Superusers can see and edit all user_profiles
    - Anyone else cannot see or edit any user_profiles.
    """

    model = UserProfile
    search_fields = ("user__username", "user__email", "account__company_name", "account__account_number")

    list_display = ("user", "account", "created_at", "updated_at")

    # this probably is not necessary since the module
    # permission is limited to superusers.
    def get_queryset(self, request: HttpRequest):
        """
        Return every UserProfile for a superuser, and none for anyone else.

        :param request: The admin request.
        :returns: The queryset.
        """
        qs = super().get_queryset(request)
        if not isinstance(request.user, User):
            logger.warning("Unexpected user type in RestrictedUserProfileAdmin.get_queryset: %s", type(request.user))
            return qs.none()
        if not request.user.is_authenticated:
            return qs.none()

        if request.user.is_superuser:
            return qs
        return qs.none()


smarter_restricted_admin_site.register(Account, AccountAdmin)
smarter_restricted_admin_site.register(AccountContact, AccountContactAdmin)
smarter_restricted_admin_site.register(Budget, BudgetAdmin)
smarter_restricted_admin_site.register(ResourceConstraint, ResourceConstraintAdmin)
smarter_restricted_admin_site.register(ResourceLock, ResourceLockAdmin)
smarter_restricted_admin_site.register(Charge, ChargeAdmin)
smarter_restricted_admin_site.register(DataExport, DataExportAdmin)
smarter_restricted_admin_site.register(AggregatedCharges, AggregatedChargesAdmin)
smarter_restricted_admin_site.register(LLMPrices, LLMPricesAdmin)
smarter_restricted_admin_site.register(UserProfile, RestrictedUserProfileAdmin)
smarter_restricted_admin_site.register(User, RestrictedUserAdmin)
