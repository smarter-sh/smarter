# pylint: disable=unused-argument
"""Django signal receivers for account app."""

from django.contrib.auth.signals import user_logged_in
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.forms.models import model_to_dict

from smarter.lib import json, logging
from smarter.lib.django.listview_cache import LISTVIEW_CACHE_ALL, connect_listview_cache
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .caching import (
    get_cached_default_account,
    get_cached_user_for_user_id,
    get_cached_user_for_username,
)
from .membership import delete_created_admin_user
from .models import (
    Account,
    Budget,
    Charge,
    DataExport,
    ResourceConstraint,
    ResourceLock,
    User,
    UserProfile,
    active_language,
    evaluate_resource_constraints,
)
from .models.budget import get_resource_lock_message
from .signals import (
    account_admin_granted,
    account_left,
    budget_exceeded,
    budget_released,
    budget_warning,
    cache_invalidate,
    charge_authorized,
    charge_declined,
    data_export_failed,
    data_export_started,
    data_export_succeeded,
    new_charge_created,
    new_user_created,
)

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.RECEIVER_LOGGING, SmarterWaffleSwitches.ACCOUNT_LOGGING]
)


@receiver(new_user_created)
def new_user_created_receiver(sender, user_profile: UserProfile, **kwargs):
    """
    Signal receiver for new_user_created signal.

    - log the creation of a new user profile.
    """
    logger.info(
        "New user created: %s, id: %s",
        user_profile,
        user_profile.id,  # type: ignore
    )


@receiver(new_charge_created)
def new_charge_created_receiver(sender, charge: Charge, **kwargs):
    """
    Signal receiver for new_charge_created signal.

    - log the creation of a new charge.
    - evaluate the budgets attached to the charged resource.
    """
    logger.debug(
        "New charge created: %s, id: %s",
        charge,
        charge.id,  # type: ignore
    )
    evaluate_resource_constraints(charge.resource_locator)


@receiver(cache_invalidate)
def cache_invalidate_receiver(sender, **kwargs):
    """
    Signal receiver for cache_invalidate signal.

    - log the cache invalidation event.
    """
    logger.debug(
        "Cache invalidation triggered.",
    )


@receiver(charge_authorized)
def charge_authorized_receiver(sender, record_locator: str, charge: str, **kwargs):
    """
    Signal receiver for charge_authorized signal.

    - log the authorization of a charge.
    """
    logger.debug(
        "Charge authorized: record_locator: %s, charge: %s",
        record_locator,
        charge,
    )


@receiver(charge_declined)
def charge_declined_receiver(sender, record_locator: str, charge: str, **kwargs):
    """
    Signal receiver for charge_declined signal.

    - log the decline of a charge.
    """
    logger.error(
        "Charge declined: record_locator: %s, charge: %s",
        record_locator,
        charge,
    )


@receiver(user_logged_in)
def user_logged_in_receiver(sender, request, user: User, **kwargs):
    """
    Signal receiver for user login.

    - verify that a UserProfile record exists for the user.
      if not, create one with the default account, and the request's language, which the
      web console chose from the language cookie or the browser's Accept-Language header.
      This is how a console sign-up gets its UserProfile.

    The user is logged by id, never by username, which is often a person's name.
    """
    # SmarterTokenAuthenticationMiddleware logs the user in on every api request that carries a token,
    # so those logins are logged at DEBUG. A sign-in to the web console is logged at INFO.
    log = logger.debug if request is not None and request.META.get("HTTP_AUTHORIZATION") else logger.info
    log("User logged in: user_id=%s", user.pk)
    try:
        UserProfile.objects.get(user=user)
    except UserProfile.DoesNotExist:
        account = get_cached_default_account()
        UserProfile.objects.create(name=user.username, user=user, account=account, language=active_language())
        logger.info(
            "created a UserProfile for user_id=%s with the default account %s",
            user.pk,
            account.account_number,
        )
    except UserProfile.MultipleObjectsReturned:
        # this is fine. the same user can have multiple UserProfiles if they belong to multiple accounts
        pass


@receiver(post_save, sender=User)
def user_post_save(sender: User, instance: User, created, **kwargs):
    """
    Signal receiver for created/saved of User model.

    Invalidates the user's cached resources, except when the save only updated
    ``last_login``. Django saves ``last_login`` on each login, and
    SmarterTokenAuthenticationMiddleware logs the user in on every api request,
    so invalidating then would empty the user's caches on every request.
    The user is logged by id, never by username.
    """
    update_fields = kwargs.get("update_fields")
    last_login_only = update_fields is not None and set(update_fields) == {"last_login"}
    # a save of last_login alone happens on every login, including every api request with a token.
    log = logger.debug if last_login_only else logger.info
    log(
        "User post_save: user_id=%s, created: %s",
        instance.pk,
        created,
    )
    if last_login_only:
        return
    get_cached_user_for_user_id(invalidate=True, user_id=instance.id)  # type: ignore[attr-defined]
    get_cached_user_for_username(invalidate=True, username=instance.username)
    if created:
        # A new User has no UserProfiles yet. Refreshing get_cached_objects() now would cache an
        # empty list, which would hide the UserProfile that is created next.
        return
    # The cached UserProfiles carry a copy of the User, e.g. is_staff, and the receivers of cache_invalidate
    # only refresh the one cached by pk, so refresh the ones cached by user and by user and account.
    UserProfile.get_cached_objects(invalidate=True, user=instance)
    user_profiles = UserProfile.objects.filter(user=instance).select_related("account")
    for user_profile in user_profiles:
        UserProfile.get_cached_object(invalidate=True, user=instance, account=user_profile.account)
        cache_invalidate.send(sender=sender, user_profile=user_profile)


@receiver(post_delete, sender=User)
def user_post_delete(sender: User, instance: User, **kwargs):
    """
    Log the deletion of a User, by id, never by username.

    :param sender: The User model.
    :param instance: The deleted User.
    """
    logger.info(
        "User post_delete: user_id=%s",
        instance.pk,
    )


@receiver(post_save, sender=UserProfile)
def user_profile_post_save(sender: UserProfile, instance: UserProfile, created, **kwargs):
    """
    Log the save of a UserProfile, and invalidate the cached copies of it and of its user's UserProfiles.

    :param sender: The UserProfile model.
    :param instance: The saved UserProfile.
    :param created: Whether it was created.
    """
    logger.info(
        "UserProfile post_save: %s, created: %s",
        instance,
        created,
    )
    # The user's cached list of UserProfiles, used by every permission queryset, changes with this one.
    UserProfile.get_cached_objects(invalidate=True, user=instance.user)
    # So do the cached copies of this one: by user and account, by pk, which the console's selected profile reads,
    # and by user alone, the user's default profile. An edit changes e.g. is_account_admin, which decides whether
    # the user administers the account. A new profile is the user's newest, so it becomes their default at once:
    # a user who joins another account moves into it.
    UserProfile.get_cached_object(invalidate=True, user=instance.user, account=instance.account)
    UserProfile.get_cached_object(invalidate=True, pk=instance.pk)


@receiver(post_delete, sender=UserProfile)
def user_profile_post_delete(sender: UserProfile, instance: UserProfile, **kwargs):
    """
    Log the deletion of a UserProfile, and invalidate the cached copies of it and of its user's UserProfiles.

    Nothing is invalidated when the User was deleted with it.

    :param sender: The UserProfile model.
    :param instance: The deleted UserProfile.
    """
    logger.info(
        "UserProfile: %s, id: %s",
        instance,
        instance.id,  # type: ignore
    )
    try:
        user = instance.user
    except User.DoesNotExist:
        # Deleted together with its User, whose cached profiles nobody can look up any more.
        return
    UserProfile.get_cached_objects(invalidate=True, user=user)
    # The user's default profile may have been this one: their newest profile becomes it again. The lookups that
    # follow an invalidation then fail for the deleted profile, or for a user who has none left, which is expected.
    try:
        UserProfile.get_cached_object(invalidate=True, user=user)
    except UserProfile.DoesNotExist:
        pass
    try:
        UserProfile.get_cached_object(invalidate=True, user=user, account=instance.account)
    except (UserProfile.DoesNotExist, Account.DoesNotExist):
        pass
    try:
        UserProfile.get_cached_object(invalidate=True, pk=instance.pk)
    except UserProfile.DoesNotExist:
        pass


# an Account's contact details are personal data, which the logs must not hold.
ACCOUNT_CONTACT_FIELDS = (
    "company_name",
    "phone_number",
    "address1",
    "address2",
    "city",
    "state",
    "postal_code",
)
"""
The Account fields that are personal data, and are never logged.

``company_name`` is often a
person's name. Log an Account by its ``account_number``, not ``str(account)``, which includes it.
"""


@receiver(post_save, sender=Account)
def account_post_save(sender: Account, instance: Account, created, **kwargs):
    """
    Log the creation or update of an Account, without its contact fields.

    :param sender: The Account model.
    :param instance: The saved Account.
    :param created: Whether it was created.
    """
    account_json = json.dumps(model_to_dict(instance, exclude=ACCOUNT_CONTACT_FIELDS))
    if created:
        logger.info("Account created: %s", account_json)
    else:
        logger.info("Account updated: %s", account_json)
        logger.info(
            "invalidating cache for Account: %s",
            instance.account_number,
        )


@receiver(post_delete, sender=Account)
def account_post_delete(sender: type[Account], instance: Account, **kwargs):
    """
    Log the deletion of an Account, and delete the admin user that was created for it.

    That user, ``<account number>-admin``, exists only for its account, and is a superuser. Its profile goes with
    the account, but without this the user would stay, a superuser that belongs to nothing.

    :param sender: The Account model.
    :param instance: The deleted Account.
    """
    logger.info(
        "Account post_delete: %s, id: %s",
        instance.account_number,
        instance.id,  # type: ignore
    )
    if instance.account_number:
        delete_created_admin_user(str(instance.account_number))


@receiver(post_save, sender=Charge)
def charge_post_save(sender: Charge, instance: Charge, created, **kwargs):
    """
    Log the save of a Charge.

    :param sender: The Charge model.
    :param instance: The saved Charge.
    :param created: Whether it was created.
    """
    charge_json = json.dumps(model_to_dict(instance))
    logger.debug(
        "Charge post_save: %s, created: %s",
        charge_json,
        created,
    )


@receiver(post_save, sender=Budget)
def budget_post_save(sender: Budget, instance: Budget, created, **kwargs):
    """Signal receiver for created/saved of Budget model.

    Changed limits apply at once.
    """
    for constraint in instance.constraints.filter(is_active=True):  # type: ignore[attr-defined]
        constraint.evaluate()


@receiver(post_save, sender=ResourceConstraint)
def resource_constraint_post_save(sender: ResourceConstraint, instance: ResourceConstraint, created, **kwargs):
    """Signal receiver for created/saved of ResourceConstraint model.

    A budget applies as soon as it is attached.
    """
    instance.evaluate()


@receiver(post_save, sender=ResourceLock)
@receiver(post_delete, sender=ResourceLock)
def resource_lock_changed(sender: ResourceLock, instance: ResourceLock, **kwargs):
    """Signal receiver for saved/deleted of ResourceLock model.

    charge_authorization() sees the change at once.
    """
    get_resource_lock_message.invalidate(instance.resource_locator)


@receiver(budget_warning)
def budget_warning_receiver(sender, resource_constraint: ResourceConstraint, actual, limit, **kwargs):
    """
    Log a warning that a resource has spent the warning threshold of its budget.

    :param sender: The sender of ``budget_warning``.
    :param resource_constraint: The resource's constraint.
    :param actual: The amount spent.
    :param limit: The budget's limit.
    """
    logger.warning(
        "Budget warning: %s has spent %s of its limit of %s.",
        resource_constraint,
        actual,
        limit,
    )


@receiver(budget_exceeded)
def budget_exceeded_receiver(sender, resource_constraint: ResourceConstraint, lock, reason: str, **kwargs):
    """
    Log a warning that a resource has exceeded its budget.

    :param sender: The sender of ``budget_exceeded``.
    :param resource_constraint: The resource's constraint.
    :param lock: The ResourceLock, or None when the budget only warns.
    :param reason: Why the budget is exceeded.
    """
    logger.warning(
        "Budget exceeded: %s %s %s",
        resource_constraint,
        "is locked." if lock else "is not locked, because the budget only warns.",
        reason,
    )


@receiver(budget_released)
def budget_released_receiver(sender, resource_constraint: ResourceConstraint, **kwargs):
    """
    Log that a resource's budget lock was released.

    :param sender: The sender of ``budget_released``.
    :param resource_constraint: The resource's constraint.
    """
    logger.info(
        "Budget released: %s is no longer locked.",
        resource_constraint,
    )


@receiver(data_export_started, dispatch_uid=f"{__name__}.data_export_started")
def data_export_started_receiver(sender, export: DataExport, **kwargs):
    """
    Log that a user started a data export, at INFO: it is a copy of everything that they own.

    :param sender: The DataExport model.
    :param export: The export.
    """
    logger.info("started data export %s of user_id=%s", export.pk, export.user_id)  # type: ignore[attr-defined]


@receiver(data_export_succeeded, dispatch_uid=f"{__name__}.data_export_succeeded")
def data_export_succeeded_receiver(sender, export: DataExport, **kwargs):
    """
    Log that a data export was stored and its link emailed, at INFO.

    :param sender: The DataExport model.
    :param export: The export.
    """
    logger.info(
        "emailed data export %s of user_id=%s: %s manifests, %s bytes",
        export.pk,
        export.user_id,  # type: ignore[attr-defined]
        export.manifest_count,
        export.size_bytes,
    )


@receiver(data_export_failed, dispatch_uid=f"{__name__}.data_export_failed")
def data_export_failed_receiver(sender, export: DataExport, error: str, **kwargs):
    """
    Log that a data export failed, at ERROR.

    :param sender: The DataExport model.
    :param export: The export.
    :param error: What went wrong.
    """
    logger.error("data export %s of user_id=%s failed: %s", export.pk, export.user_id, error)  # type: ignore[attr-defined]


@receiver(account_left, dispatch_uid=f"{__name__}.account_left")
def account_left_receiver(sender, user_id: int, account_id: int, **kwargs):
    """
    Log that a user left an account, and that what they owned there was deleted, at INFO.

    :param sender: The UserProfile model.
    :param user_id: The user's id.
    :param account_id: The account's id.
    """
    logger.info("user_id=%s left account_id=%s", user_id, account_id)


@receiver(account_admin_granted, dispatch_uid=f"{__name__}.account_admin_granted")
def account_admin_granted_receiver(sender, user_profile: UserProfile, **kwargs):
    """
    Log that a user was made the administrator of an account, at INFO.

    :param sender: The UserProfile model.
    :param user_profile: The user's profile in the account.
    """
    logger.info(
        "user_id=%s is now an administrator of account_id=%s",
        user_profile.user_id,  # type: ignore[attr-defined]
        user_profile.account_id,  # type: ignore[attr-defined]
    )


# a user profile, an account or a resource's tags can change what every list shows: its owners,
# what each user may see, and the tags column.
connect_listview_cache(LISTVIEW_CACHE_ALL, "account.UserProfile", "account.Account", "taggit.TaggedItem")
