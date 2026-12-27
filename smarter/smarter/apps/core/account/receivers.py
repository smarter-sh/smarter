# pylint: disable=unused-argument
"""
The signal receivers of the Account app: what follows automatically when an account, a user or a charge changes.

Django connects the receivers when the app is loaded. Most of them write a log entry, so that an operator can
reconstruct what happened. Several others keep the platform consistent, whichever code made the change: a view, a
management command or the Django admin.

**What the receivers do besides logging**

- **Users**: :func:`user_logged_in_receiver` creates the UserProfile of a user who has none, which is how a web console
  sign-up joins the default account.
- **Caches**: :func:`user_post_save`, :func:`user_profile_post_save` and :func:`user_profile_post_delete` replace the
  cached copies of users and profiles, which every permission check reads.
  :func:`drop_cached_copies_of_deleted_resource` removes a deleted resource from the cache.
- **Accounts**: :func:`account_post_delete` deletes the admin user that was created for a deleted account.
- **Budgets**: :func:`new_charge_created_receiver`, :func:`budget_post_save` and :func:`resource_constraint_post_save`
  compare spending with the budgets at once, and :func:`resource_lock_changed` clears the cached lock of a resource.
- **List views**: the last statement of the module clears the console's cached lists when a profile, an account or a tag
  changes.

For example, when a student's prompt completes, a Celery task creates a Charge, which sends ``new_charge_created``.
:func:`new_charge_created_receiver` evaluates the student's budget. If the charge reached the limit, the budget creates
a ResourceLock, :func:`resource_lock_changed` clears the cached answer, and the student's next prompt is refused.

**Privacy**

A user is logged by id, never by username, which is often a person's name. An account is logged without its contact
details (``ACCOUNT_CONTACT_FIELDS``).
"""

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
    MetaDataWithOwnershipModel,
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
    Log that a UserProfile was created.

    :param sender: The UserProfile model.
    :param user_profile: The new profile.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.info(
        "New user created: %s, id: %s",
        user_profile,
        user_profile.id,  # type: ignore
    )


@receiver(new_charge_created)
def new_charge_created_receiver(sender, charge: Charge, **kwargs):
    """
    Log a new charge, and evaluate the budgets that are attached to the charged resource.

    The evaluation can lock the resource, and send ``budget_warning`` or ``budget_exceeded``.

    :param sender: The Charge model.
    :param charge: The new charge.
    :param kwargs: Additional signal arguments, which are ignored.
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
    Log that a cache invalidation was requested.

    It clears nothing itself. The senders have already cleared the cached objects that they know of.

    :param sender: The class that sent the signal.
    :param kwargs: Additional signal arguments, e.g. ``user_profile``, which are ignored.
    """
    logger.debug(
        "Cache invalidation triggered.",
    )


@receiver(charge_authorized)
def charge_authorized_receiver(sender, record_locator: str, charge: str, **kwargs):
    """
    Log that a charge to a resource was authorized.

    :param sender: The function :func:`~smarter.apps.core.account.models.budget.charge_authorization`.
    :param record_locator: The record locator of the resource.
    :param charge: The ``on_behalf_of`` of the authorization: the name of what is about to spend on the resource.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.debug(
        "Charge authorized: record_locator: %s, charge: %s",
        record_locator,
        charge,
    )


@receiver(charge_declined)
def charge_declined_receiver(sender, record_locator: str, charge: str, **kwargs):
    """
    Log, as an error, that a budget's lock refused a charge to a resource.

    :param sender: The function :func:`~smarter.apps.core.account.models.budget.charge_authorization`.
    :param record_locator: The record locator of the locked resource.
    :param charge: The ``on_behalf_of`` of the authorization: the name of what was about to spend on the resource.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    logger.error(
        "Charge declined: record_locator: %s, charge: %s",
        record_locator,
        charge,
    )


@receiver(user_logged_in)
def user_logged_in_receiver(sender, request, user: User, **kwargs):
    """
    Log a login, and create a UserProfile for a user who has none.

    The new profile is in the default account, and has the request's language, which the web console chose from the
    language cookie or the browser's Accept-Language header. This is how a console sign-up gets its UserProfile.

    The user is logged by id, never by username, which is often a person's name.

    :param sender: The class of the user.
    :param request: The request, or None.
    :param user: The user who logged in.
    :param kwargs: Additional signal arguments, which are ignored.
    :raises SmarterConfigurationError: If a profile is needed, and there is no default account.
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
    Log the save of a User, and replace the cached copies of the user and of their UserProfiles.

    Nothing is replaced when the save only updated ``last_login``. Django saves ``last_login`` on each login, and
    SmarterTokenAuthenticationMiddleware logs the user in on every api request,
    so invalidating then would empty the user's caches on every request.
    The user is logged by id, never by username.

    It sends ``cache_invalidate`` for each of the user's profiles.

    :param sender: The User model.
    :param instance: The saved User.
    :param created: Whether it was created. A new user has no profiles yet, so only the user is cached.
    :param kwargs: Additional signal arguments, of which ``update_fields`` is read.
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
    :param kwargs: Additional signal arguments, which are ignored.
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
The Account fields that are personal data, which are never logged.

``company_name`` is one of them, because it is often a person's name. In a log message, identify an Account by its
``account_number``.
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


@receiver(post_delete, dispatch_uid=f"{__name__}.drop_cached_copies_of_deleted_resource")
def drop_cached_copies_of_deleted_resource(sender, instance, **kwargs):
    """
    Remove a deleted resource from the cache, whichever code deleted it.

    Django sends the signal for each row of a queryset's ``delete()``, and for each resource that is deleted with its
    owner. Instances of models that aren't a
    :class:`~smarter.apps.core.account.models.MetaDataWithOwnershipModel` are ignored.

    :param sender: The model of the deleted instance.
    :param instance: The deleted instance.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    if isinstance(instance, MetaDataWithOwnershipModel):
        instance.drop_cached_copies()


@receiver(post_delete, sender=Account)
def account_post_delete(sender: type[Account], instance: Account, **kwargs):
    """
    Log the deletion of an Account, and delete the admin user that was created for it.

    That user, ``<account number>-admin``, exists only for its account. Its profile is deleted with the account, but the
    user itself would otherwise remain, and belong to no account. See
    :func:`~smarter.apps.core.account.membership.members.delete_created_admin_user`.

    :param sender: The Account model.
    :param instance: The deleted Account.
    :param kwargs: Additional signal arguments, which are ignored.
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
    """
    Evaluate a saved Budget for each resource that it is attached to, so that changed limits apply at once.

    The evaluation can lock or unlock the resources, and send the budget signals.

    :param sender: The Budget model.
    :param instance: The saved Budget.
    :param created: Whether it was created.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    for constraint in instance.constraints.filter(is_active=True):  # type: ignore[attr-defined]
        constraint.evaluate()


@receiver(post_save, sender=ResourceConstraint)
def resource_constraint_post_save(sender: ResourceConstraint, instance: ResourceConstraint, created, **kwargs):
    """
    Evaluate a saved ResourceConstraint, so that a budget applies as soon as it is attached.

    The evaluation can lock or unlock the resource, and send the budget signals.

    :param sender: The ResourceConstraint model.
    :param instance: The saved ResourceConstraint.
    :param created: Whether it was created.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    instance.evaluate()


@receiver(post_save, sender=ResourceLock)
@receiver(post_delete, sender=ResourceLock)
def resource_lock_changed(sender: ResourceLock, instance: ResourceLock, **kwargs):
    """
    Clear the cached lock of a resource whose ResourceLock was saved or deleted.

    The next :func:`~smarter.apps.core.account.models.budget.charge_authorization` therefore sees the change at once.

    :param sender: The ResourceLock model.
    :param instance: The ResourceLock.
    :param kwargs: Additional signal arguments, which are ignored.
    """
    get_resource_lock_message.invalidate(instance.resource_locator)


@receiver(budget_warning)
def budget_warning_receiver(sender, resource_constraint: ResourceConstraint, actual, limit, **kwargs):
    """
    Log a warning that a resource's spending reached the warning threshold of its budget.

    :param sender: The sender of ``budget_warning``.
    :param resource_constraint: The resource's constraint.
    :param actual: The amount spent, in the budget's unit.
    :param limit: The limit whose threshold was reached.
    :param kwargs: Additional signal arguments, which are ignored.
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
    Log a warning that a resource's spending reached a limit of its budget.

    :param sender: The sender of ``budget_exceeded``.
    :param resource_constraint: The resource's constraint.
    :param lock: The ResourceLock, or None when the budget only warns.
    :param reason: Which limit was reached.
    :param kwargs: Additional signal arguments, which are ignored.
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
