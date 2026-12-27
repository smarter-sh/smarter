# pylint: disable=C0115,W0212
"""
Django admin classes of the account app: accounts, contacts, users, budgets, charges, prices and data exports.

Operators use these pages to inspect and correct the platform's account data. Each class describes the list and the form
of one model, and is registered on :data:`~smarter.apps.core.account.admin.site.smarter_restricted_admin_site` at the
end of this module. The base classes, which decide who may see and change which rows, are in
:mod:`smarter.apps.core.account.admin.site`.

**Who sees what**

- **Accounts, contacts and users**: a superuser sees every row, and a staff user sees those of their own accounts.
- **All other models**: superusers only. Budgets, constraints, locks, charges and prices have no owner that a staff user
  could be matched with.

Charges, aggregated charges and data exports are records that the platform writes, so their fields are read-only.

:func:`smarter_filter_queryset_for_user_profile` limits a queryset to the rows that a user's role allows.
"""

from typing import Optional

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.core.exceptions import FieldError
from django.db.models import QuerySet
from django.http.request import HttpRequest

from smarter.apps.core.account.models import (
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
    User,
    UserProfile,
    get_resolved_user,
)
from smarter.lib import logging

from .site import (
    SmarterStaffOnlyModelAdmin,
    SmarterSuperUserOnlyModelAdmin,
    smarter_admin_account_ids,
    smarter_admin_user,
    smarter_is_staff,
    smarter_restricted_admin_site,
)

logger = logging.getSmarterLogger(__name__)


def _user_role_name(user_profile: UserProfile) -> str:
    """
    Return the name of the role of a user profile's user, for logging.

    :param user_profile: The user profile.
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
    Return the rows of a queryset that a staff user's profile owns.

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
    Return the rows of a queryset that a user profile owns.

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
    Return the rows of a queryset that are shared with a user: those that the account's administrator owns.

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
    Return the rows of a queryset that a customer may see: their own, and those that the account's administrator owns.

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
    Return the rows of a queryset that a user may see, according to the user's role.

    - **Superuser**: every row.
    - **Staff**: the rows that the user's own profile owns. Rows of other users of the same account are not included.
    - **Customer**, any other user: the rows that the user's profile owns, and those that the account's administrator
      owns, which are shared with the account.
    - **No profile**: no rows.

    .. warning::

        Except for a superuser, this function works only for models that inherit from
        :class:`~smarter.apps.core.account.models.MetaDataWithOwnershipModel`, whose ``user_profile`` field holds the
        owner. For another model, the filter's ``FieldError`` is logged and the result is empty.

    FIX NOTE: refactor this to use SmarterQuerySetWithPermissions().

    :param user_profile: The profile of the user who sent the request, or None.
    :param qs: The queryset to filter.
    :param account_filter: The name of the field that holds the row's account, to limit a customer's rows to their
        account as well, or None.
    :param user_profile_filter: The name of the field that holds the owner's user profile.
    :returns: The rows that the user may see.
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
    """
    The admin page of :class:`~smarter.apps.core.account.models.Account`: the organizational units on the platform.

    An account is a container for people and their resources. It can stand for a company, a functional area such as
    marketing, a section of a course, or any other organizational unit.

    Superusers list and edit every account and may add one. A staff user sees only the accounts that they belong to, and
    can view them but not change or delete them, because
    :func:`~smarter.apps.core.account.admin.site.smarter_has_ud_permission` refuses changes to accounts by anybody but a
    superuser.

    The account number of an existing account is read-only, because record locators, URLs and api clients refer to it.
    """

    model = Account

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = ("company_name", "account_number", "created_at", "updated_at")
    search_fields = ("company_name", "account_number")

    def get_readonly_fields(self, request, obj=None):
        """
        Return the read-only fields, which include the account number of an existing account.

        The number is read-only for superusers too, because it never changes.

        :param request: The admin request.
        :param obj: The account, or None for a new one, which may be given a number.
        :returns: The names of the fields.
        """
        readonly_fields = super().get_readonly_fields(request, obj)
        if obj is None:
            return readonly_fields
        return (*readonly_fields, "account_number")

    def get_queryset(self, request: HttpRequest):
        """
        Return the accounts that the request's user may see.

        :param request: The admin request.
        :returns: Every account for a superuser, and the accounts that a staff user belongs to.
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
    """
    The admin page of :class:`~smarter.apps.core.account.models.AccountContact`: who receives email about an account.

    Superusers list and edit every contact. A staff user sees the contacts of the accounts that they belong to, and can
    view them but not change them, because an account contact isn't an owned resource that ownership permission could be
    checked for.

    Saving a new contact here sends the welcome email to its address, as creating one anywhere else does.
    """

    model = AccountContact
    search_fields = ("first_name", "last_name", "email", "account__company_name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = ("account", "first_name", "last_name", "email", "phone", "is_primary")

    def get_queryset(self, request: HttpRequest):
        """
        Return the contacts that the request's user may see.

        :param request: The admin request.
        :returns: Every contact for a superuser, and the contacts of the accounts that a staff user belongs to.
        """
        qs = super().get_queryset(request)
        user = smarter_admin_user(request)
        if user is None:
            return qs.none()
        if user.is_superuser:
            return qs
        return qs.filter(account_id__in=smarter_admin_account_ids(user))


class ResourceConstraintInline(admin.TabularInline):
    """
    The table of a budget's resources on the budget's admin page.

    :class:`BudgetAdmin` includes it, so that an operator can attach a budget to resources and detach it while editing
    the budget. Each row is one :class:`~smarter.apps.core.account.models.ResourceConstraint`, which identifies the
    resource by its resource locator.

    ``warned_at`` and ``exceeded_at`` are read-only: the platform sets them when the resource's spending reaches the
    budget's warning threshold and its limit.
    """

    model = ResourceConstraint
    extra = 0
    fields = ("resource_locator", "is_active", "start_date", "warned_at", "exceeded_at")
    readonly_fields = ("warned_at", "exceeded_at")


class BudgetAdmin(SmarterSuperUserOnlyModelAdmin):
    """
    The admin page of :class:`~smarter.apps.core.account.models.Budget`: spending limits that apply to resources.

    A budget might allow each student of a course $10 per month, or a department's LLMClient a total of $500.

    Only superusers may open it, because they define the platform's budgets. The form includes the budget's resources
    (:class:`ResourceConstraintInline`), so a budget and the resources that it limits are edited together.
    """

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
        Return the budgets that the request's user may see.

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
    """
    The admin page of :class:`~smarter.apps.core.account.models.ResourceConstraint`: which budget limits which resource.

    Only superusers may open it. The list spans all budgets, so an operator can search for a resource locator to find
    the budgets that apply to a resource, and see when each last issued a warning or was exceeded. :class:`BudgetAdmin`
    shows the same rows, one budget at a time.
    """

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
        Return the resource constraints that the request's user may see.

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
    The admin page of :class:`~smarter.apps.core.account.models.DataExport`: who downloaded their data, and when.

    Only superusers may open it. They use it to see whether a user's Download My Data succeeded, at which step it
    failed, and how many manifests it contained.

    Every field is read-only and no row can be added, because
    :func:`smarter.apps.core.account.tasks.data_exports.create_data_export` writes the rows. A superuser can still
    delete a row.
    """

    model = DataExport

    list_display = ("user", "status", "step", "manifest_count", "failed_count", "size_bytes", "created_at")
    list_filter = ("status",)
    search_fields = ("user__username", "user__email")
    date_hierarchy = "created_at"

    def get_readonly_fields(self, request, obj=None):
        """
        Return every field of the model, so that the whole form is read-only.

        :param request: The admin request.
        :param obj: The export, or None.
        :returns: The names of the fields.
        """
        return [field.name for field in self.model._meta.fields]  # pylint: disable=protected-access

    def has_add_permission(self, request: HttpRequest, obj=None) -> bool:
        """
        Return False: users start exports from the user menu, not in the admin.

        :param request: The admin request.
        :param obj: Unused, as in the base class.
        :returns: False.
        """
        return False


class ResourceLockAdmin(SmarterSuperUserOnlyModelAdmin):
    """
    The admin page of :class:`~smarter.apps.core.account.models.ResourceLock`: resources that a budget has blocked.

    The platform locks a resource when its spending exceeds a budget whose action is to lock it. Only superusers may
    open the page. They search it for a resource locator to find out why a resource is refused, from ``reason`` and
    ``resource_constraint``, and until when, from ``expiration_date``.
    """

    model = ResourceLock

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = ("resource_locator", "resource_constraint", "expiration_date", "reason")
    search_fields = ("resource_locator",)

    def get_queryset(self, request: HttpRequest):
        """
        Return the resource locks that the request's user may see.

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
    The read-only admin page of :class:`~smarter.apps.core.account.models.Charge`: charges for the use of resources.

    A charge records the tokens and the cost of one use of one resource. A prompt to an LLMClient, for example,
    creates a charge to the LLMClient, one to the Provider, one to the user who is billed, and one to that user's
    account.

    Only superusers may open it. A charge has a resource locator instead of an owner, so the admin can't limit the list
    to a staff user's account. An account's users see their own charges in the web console.

    Charges can't be added, changed or deleted here, because bills and budgets are calculated from them.
    """

    model = Charge

    def get_readonly_fields(self, request, obj=None):
        """
        Return every field of the model, so that the whole form is read-only.

        :param request: The admin request.
        :param obj: The charge, or None.
        :returns: The names of the fields.
        """
        # pylint: disable=protected-access
        return [field.name for field in self.model._meta.fields]

    def has_add_permission(self, request, obj=None):
        """
        Return False: the platform records charges, not an operator.

        :param request: The admin request.
        :param obj: Unused.
        :returns: False.
        """
        return False

    def has_change_permission(self, request, obj=None):
        """
        Return False: a charge is not changed after it is recorded.

        :param request: The admin request.
        :param obj: The charge, or None.
        :returns: False.
        """
        return False

    def has_delete_permission(self, request, obj=None):
        """
        Return False: a charge can't be deleted in the admin.

        :param request: The admin request.
        :param obj: The charge, or None.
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
    The admin page of :class:`~smarter.apps.core.account.models.LLMPrices`: what the platform charges for tokens.

    Only superusers may open it, because the prices are the same for every account. This page is where an operator sets
    them. A model without a price costs nothing, so check the list after adding a provider or a model.

    A price that an operator changes here is marked as set by a person (:attr:`LLMPriceSource.HUMAN
    <smarter.apps.core.account.models.LLMPriceSource.HUMAN>`), unless the operator also chooses another source.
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
        Save a price, and mark it as set by a person if the operator changed the amount.

        The source is left as the operator chose it if they changed the source too.

        :param request: The admin request.
        :param obj: The price.
        :param form: The admin form.
        :param change: True if the price already existed.
        """
        price_fields = {"price", "input_price", "output_price"}
        changed_fields = set(form.changed_data)
        price_changed = bool(price_fields & changed_fields)
        if price_changed and "source" not in changed_fields:
            obj.source = LLMPriceSource.HUMAN
        super().save_model(request, obj, form, change)


class AggregatedChargesAdmin(SmarterSuperUserOnlyModelAdmin):
    """
    The read-only admin page of :class:`~smarter.apps.core.account.models.AggregatedCharges`: charges by hour.

    A scheduled task adds up each resource's charges by hour and charge type, and later combines the hours of earlier
    months into days. Budgets and the dashboard read the totals. Only superusers may open the page, for the same reason
    as :class:`ChargeAdmin`: a total has a resource locator instead of an owner.

    The totals can't be added, changed or deleted here, because the platform calculates them.
    """

    model = AggregatedCharges

    def get_readonly_fields(self, request, obj=None):
        """
        Return every field of the model, so that the whole form is read-only.

        :param request: The admin request.
        :param obj: The total, or None.
        :returns: The names of the fields.
        """
        # pylint: disable=protected-access
        return [field.name for field in self.model._meta.fields]

    def has_add_permission(self, request, obj=None):
        """
        Return False: the platform calculates the totals.

        :param request: The admin request.
        :param obj: Unused.
        :returns: False.
        """
        return False

    def has_change_permission(self, request, obj=None):
        """
        Return False: a total can't be changed in the admin.

        :param request: The admin request.
        :param obj: The total, or None.
        :returns: False.
        """
        return False

    def has_delete_permission(self, request, obj=None):
        """
        Return False: a total can't be deleted in the admin.

        :param request: The admin request.
        :param obj: The total, or None.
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
    The admin page of :class:`~django.contrib.auth.models.User`, limited to the users of a staff user's account.

    It replaces Django's own user admin, which would let every staff user see all of the platform's users.

    - **Superusers** see, edit and delete every user.
    - **Staff** may edit the users of their own account, but not their username, ``is_staff`` or ``is_superuser``. They
      can't delete a user.
    - **Anyone else** has no access.

    Users can't be added here. ``manage.py create_user`` and the web console's Add New User page also create the user's
    profile and send the welcome email, which this form would not do.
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
        """
        Return False: ``manage.py create_user`` adds users, with their profile and the welcome email.

        :param request: The admin request.
        :returns: False.
        """
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        """
        Return whether the request's user may delete users: only a superuser may.

        :param request: The admin request.
        :param obj: The user to delete, or None.
        :returns: True for an authenticated superuser.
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
        Return whether the request's user may change a user: a superuser may, and staff may within their own account.

        :param request: The admin request.
        :param obj: The user to change, or None for the list, which only a superuser may change.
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
        Return whether a staff user and the user being changed belong to the same account.

        :param staff_user: The staff user who sent the request.
        :param obj: The user to change, or None.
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
        Return whether the admin's index shows the Users page: it does for staff and superusers.

        :param request: The admin request.
        :returns: True if :func:`~smarter.apps.core.account.admin.site.smarter_is_staff` accepts the request.
        """
        return smarter_is_staff(request)  # type: ignore

    @admin.display(description="Account")
    def profile_account(self, obj) -> Optional[Account]:
        """
        Return the account that the list's Account column shows for a user.

        :param obj: The user.
        :returns: The account of the user's profile, or None if the user has no profile.
        """
        userprofile = UserProfile.get_cached_object(user=obj)
        if userprofile:
            return userprofile.account
        return None

    def get_queryset(self, request):
        """
        Return the users that the request's user may see.

        :param request: The admin request.
        :returns: Every user for a superuser, the users of the same account for a staff user, and no users for anyone
            else.
        """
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
        Return the fields that the request's user may not change.

        :param request: The admin request.
        :param obj: The user being viewed, or None.
        :returns: For a superuser, the username and dates; for a staff user, also ``is_superuser`` and ``is_staff``; for
            anyone else, every field.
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
    The admin page of :class:`~smarter.apps.core.account.models.UserProfile`: which user belongs to which account.

    A user profile is one person's membership of one account, such as a student's place in a course. It owns the
    resources that the person creates there, so an incorrect change can give a user access to another account's
    resources. Only superusers may open the page. :meth:`get_queryset` checks this again and returns no rows to anyone
    else.
    """

    model = UserProfile
    search_fields = ("user__username", "user__email", "account__company_name", "account__account_number")

    list_display = ("user", "account", "created_at", "updated_at")

    def get_readonly_fields(self, request, obj=None):
        """
        Return the read-only fields, which include the user and the account of an existing profile.

        The profile owns resources, which would move with it, so
        :meth:`UserProfile.save() <smarter.apps.core.account.models.UserProfile.save>` refuses to change either.

        :param request: The admin request.
        :param obj: The profile that is being edited, or None when one is being added.
        :returns: The names of the fields.
        """
        readonly_fields = super().get_readonly_fields(request, obj)
        if obj is None:
            return readonly_fields
        return (*readonly_fields, "user", "account")

    # this probably is not necessary since the module
    # permission is limited to superusers.
    def get_queryset(self, request: HttpRequest):
        """
        Return every user profile for a superuser, and no rows for anyone else.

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
