"""
The Users page's api, under the console's account api, ``/api/web/account/``.

- ``POST find-users/``: the users whose name, username or email address matches some text, at most
  :data:`MAX_FOUND_USERS`. It saves nothing: it is a ``POST`` so that people's names and addresses aren't in urls, which
  servers log.
- ``GET user-editor/``: a user to show and change: the one whose id is ``user``, or else the signed-in user. ``account``
  is the number of the account that their language, Account admin and Test user are about, since a user has those in
  each account that they belong to.
- ``POST user-editor/``: save a user, a :class:`~smarter.apps.core.account.api.web.contract.SaveUserRequest`. Only the values
  that differ from the user's own are checked and saved.

Only a staff user or a superuser may call it:

- A superuser finds and changes anyone.
- A staff user finds the users of the accounts that they belong to. They change themselves, and the ordinary users all
  of whose accounts they belong to too. Anyone else is read-only to them: an email address and a password are the keys
  to a user, so changing those of a superuser, of other staff, or of someone who is also in another account, would open
  what the staff user has no right to.
- Only a superuser makes someone a superuser.
- Nobody changes a username, by which a User manifest finds its user.
- A staff user doesn't change their own role, or make themselves inactive, an account admin or a test user. A superuser
  may, except that the platform always keeps an active superuser: nobody else could make another.

The accounts that the user belongs to are changed by :mod:`smarter.apps.core.account.api.web.user_accounts`.

This endpoint is part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from http import HTTPStatus
from typing import Literal, Optional

from django import http
from django.conf import settings
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q, QuerySet
from django.utils.translation import gettext as _
from pydantic import ValidationError
from pydantic.alias_generators import to_camel

from smarter.apps.core.account.api.web.administered_accounts import (
    account_choice,
    accounts_to_add_to,
    may_add_users,
)
from smarter.apps.core.account.api.web.contract import (
    ExistingUser,
    FindUsersRequest,
    FoundUser,
    FoundUsers,
    SaveUserRequest,
    UserAccount,
    UserDetail,
)
from smarter.apps.core.account.api.web.reports.contract import MAX_FILTER_LENGTH
from smarter.apps.core.account.api.web.views import errors_response
from smarter.apps.core.account.models import (
    AccountContact,
    User,
    UserProfile,
    get_resolved_user,
)
from smarter.lib import json, logging
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.views import SmarterAuthenticatedNeverCachedWebView
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

MAX_FOUND_USERS = 20
"""The most users that the page suggests at once."""

PERSON_FIELDS = ("email", "first_name", "last_name")
"""The fields of a user that their contacts in their accounts have too."""

PROFILE_FIELDS = ("language", "is_account_admin", "is_test")
"""The fields that a user has in each of their accounts."""


class UserRefusedError(Exception):
    """A change to a user that can't be saved, with why, in the session's language."""


def users_to_find(acting_user: User) -> QuerySet[User]:
    """
    The users that a user may find and open.

    :param acting_user: A user who may add users.
    :returns: Everyone, for a superuser, or else themselves and the users of the accounts that they belong to.
    """
    if acting_user.is_superuser:
        return User.objects.all()
    account_ids = accounts_to_add_to(acting_user).order_by().values("pk")
    member_ids = UserProfile.objects.filter(account_id__in=account_ids).values("user_id")
    return User.objects.filter(Q(pk=acting_user.pk) | Q(pk__in=member_ids))


def find_users(acting_user: User, text: str) -> FoundUsers:
    """
    The users that the page suggests for some text.

    :param acting_user: The user who looks for them.
    :param text: What they typed. A user matches if each word is part of their name, username or email address.
    :returns: The users, by name, at most :data:`MAX_FOUND_USERS`.
    """
    users = users_to_find(acting_user)
    for word in text.split():
        in_name = Q(first_name__icontains=word) | Q(last_name__icontains=word)
        in_login = Q(username__icontains=word) | Q(email__icontains=word)
        users = users.filter(in_name | in_login)
    found = []
    for user in users.order_by("first_name", "last_name", "username")[:MAX_FOUND_USERS]:
        found_user = FoundUser(id=user.pk, username=user.username, email=user.email, name=user.get_full_name())
        found.append(found_user)
    return FoundUsers(users=found)


def may_change(user: User, acting_user: User) -> bool:
    """
    Whether a user may change another, or themselves.

    :param user: The user to change, whom the acting user may find.
    :param acting_user: The user who would change them.
    :returns: True for a superuser, for oneself, and for an ordinary user all of whose accounts the acting user
        belongs to.
    """
    if acting_user.is_superuser or user.pk == acting_user.pk:
        return True
    if user.is_staff or user.is_superuser:
        return False
    account_ids = accounts_to_add_to(acting_user).order_by().values("pk")
    elsewhere = UserProfile.objects.filter(user=user).exclude(account_id__in=account_ids)
    return not elsewhere.exists()


def locked_fields(user: User, user_profile: Optional[UserProfile], acting_user: User) -> set[str]:
    """
    Return the fields of a user that another may not change.

    :param user: The user.
    :param user_profile: The profile that the page shows, if they have one.
    :param acting_user: The user who would change them.
    :returns: The fields' names, as :class:`~smarter.apps.core.account.api.web.contract.ExistingUser` has them.
    """
    if not may_change(user, acting_user):
        return set(ExistingUser.model_fields)
    locked = {"username"}
    if user.pk == acting_user.pk and not acting_user.is_superuser:
        # staff don't lock themselves out, or raise their own role.
        locked |= {"role", "is_active", "is_account_admin", "is_test"}
    if user_profile is None:
        locked |= set(PROFILE_FIELDS)
    return locked


def may_remove_from_accounts(user: User, acting_user: User) -> bool:
    """
    Whether a user may remove another, or themselves, from one of their accounts.

    :param user: The user, whom the acting user may find.
    :param acting_user: The user who would remove them.
    :returns: False for a user of one account, and for a staff user's own, whose users they would no longer administer.
    """
    if not may_change(user, acting_user):
        return False
    if user.pk == acting_user.pk and not acting_user.is_superuser:
        return False
    return UserProfile.objects.filter(user=user).count() > 1


def user_role(user: User) -> Literal["user", "staff", "superuser"]:
    """
    Return a user's role, as the page names it.

    :param user: The user.
    :returns: The role. A superuser who is staff too is a superuser.
    """
    if user.is_superuser:
        return "superuser"
    if user.is_staff:
        return "staff"
    return "user"


def visible_profiles(user: User, acting_user: User) -> list[UserProfile]:
    """
    Return the user's profiles in the accounts that another administers.

    :param user: The user.
    :param acting_user: The other.
    :returns: The profiles, by the account's name. The user may have others, which the page doesn't show.
    """
    account_ids = accounts_to_add_to(acting_user).order_by().values("pk")
    profiles = UserProfile.objects.filter(user=user, account_id__in=account_ids).select_related("account")
    return list(profiles.order_by("account__company_name", "pk"))


def choose_profile(profiles: list[UserProfile], user: User, account_number: str) -> Optional[UserProfile]:
    """
    Return the profile that the page shows.

    :param profiles: The user's profiles that it may show.
    :param user: The user.
    :param account_number: The number of the account that the page asks for, or empty.
    :returns: The profile in that account, or else the one that the web console acts as for the user. None if they
        have none.
    """
    for profile in profiles:
        if profile.account.account_number == account_number:
            return profile
    if not profiles:
        return None
    try:
        default_profile = UserProfile.get_cached_object(user=user)
    except UserProfile.DoesNotExist:
        default_profile = None
    if default_profile is not None:
        for profile in profiles:
            if profile.pk == default_profile.pk:
                return profile
    return profiles[0]


def existing_values(user: User, user_profile: Optional[UserProfile]) -> ExistingUser:
    """
    Return a user's values.

    :param user: The user.
    :param user_profile: Their profile in the account that the page shows, if any.
    :returns: The values, with an empty password.
    """
    language = settings.LANGUAGE_CODE
    is_account_admin = False
    is_test = False
    if user_profile is not None:
        language = user_profile.language
        is_account_admin = user_profile.is_account_admin
        is_test = user_profile.is_test
    return ExistingUser(
        username=user.username,
        email=user.email,
        first_name=user.first_name,
        last_name=user.last_name,
        password="",  # nosec B106: no password is ever sent.
        role=user_role(user),
        is_active=user.is_active,
        language=language,
        is_account_admin=is_account_admin,
        is_test=is_test,
    )


def user_detail(user: User, acting_user: User, account_number: str) -> UserDetail:
    """
    Return a user, as the page shows them.

    :param user: The user, whom the acting user may find.
    :param acting_user: The user who opens them.
    :param account_number: The number of the account to show them in, or empty.
    :returns: Their values, and which of them the acting user may not change.
    """
    profiles = visible_profiles(user, acting_user)
    user_profile = choose_profile(profiles, user, account_number)
    account = None
    if user_profile is not None:
        account = account_choice(user_profile.account)
    accounts = []
    for profile in profiles:
        choice = account_choice(profile.account)
        user_account = UserAccount(
            account_number=choice.account_number, name=choice.name, is_active=profile.account.is_active
        )
        accounts.append(user_account)
    own_account_ids = [profile.account_id for profile in profiles]  # type: ignore[attr-defined]
    has_other_accounts = accounts_to_add_to(acting_user).exclude(pk__in=own_account_ids).exists()
    locked = [to_camel(name) for name in sorted(locked_fields(user, user_profile, acting_user))]
    return UserDetail(
        id=user.pk,
        user=existing_values(user, user_profile),
        account=account,
        accounts=accounts,
        can_add_accounts=has_other_accounts and may_change(user, acting_user),
        can_remove_accounts=may_remove_from_accounts(user, acting_user),
        locked_fields=locked,
        is_self=user.pk == acting_user.pk,
        can_make_superuser=acting_user.is_superuser,
    )


def check_person(user: User, changed: set[str]) -> None:
    """
    Check a user's new email address and name.

    :param user: The user, with the new values, not yet saved.
    :param changed: The names of the fields that changed.
    :raises UserRefusedError: If one is missing, invalid, too long, or another user's.
    """
    changed_person_fields = changed.intersection(PERSON_FIELDS)
    if not changed_person_fields:
        return
    for name in changed_person_fields:
        if not getattr(user, name):
            raise UserRefusedError(_("Enter an email address, a first name and a last name."))
    # a value that didn't change isn't checked: it may be older than today's rules.
    unchanged = [field.name for field in User._meta.fields if field.name not in changed_person_fields]
    try:
        user.clean_fields(exclude=unchanged)
    except DjangoValidationError as e:
        raise UserRefusedError(" ".join(e.messages)) from e
    if "email" not in changed:
        return
    if not SmarterValidator.is_valid_email(user.email):
        raise UserRefusedError(_("The email address isn't valid."))
    if User.objects.filter(email__iexact=user.email).exclude(pk=user.pk).exists():
        raise UserRefusedError(_("This email address belongs to another user."))


def change_role(user: User, role: str, acting_user: User) -> None:
    """
    Set a user's new role.

    :param user: The user, not yet saved.
    :param role: The role.
    :param acting_user: The user who changes it.
    :raises UserRefusedError: If only a superuser may.
    """
    if role == "superuser" and not acting_user.is_superuser:
        raise UserRefusedError(_("Only a superuser can make someone a superuser."))
    user.is_superuser = role == "superuser"
    user.is_staff = role != "user"


def change_password(user: User, password: str) -> None:
    """
    Check a user's new password with Django's password validators, and set it.

    :param user: The user, not yet saved.
    :param password: The password.
    :raises UserRefusedError: If a validator refuses it.
    """
    try:
        validate_password(password, user=user)
    except DjangoValidationError as e:
        raise UserRefusedError(" ".join(e.messages)) from e
    user.set_password(password)


def update_contacts(user: User, old_email: str) -> None:
    """
    Give a user's contacts, in each account that they belong to, the user's email address and name.

    An account writes to its contacts, so without this it would go on writing to the old address. The rows are updated
    directly, because saving a contact can send the welcome email.

    :param user: The user, as saved.
    :param old_email: The email address that they had.
    """
    if not old_email:
        return
    account_ids = UserProfile.objects.filter(user=user).values_list("account_id", flat=True)
    for account_id in list(account_ids):
        contacts = AccountContact.objects.filter(account_id=account_id)
        contact = contacts.filter(email__iexact=old_email).first()
        if contact is None:
            continue
        values = {"first_name": user.first_name or "account", "last_name": user.last_name or "contact"}
        # the account may have the new address as a contact of its own already.
        if not contacts.filter(email__iexact=user.email).exclude(pk=contact.pk).exists():
            values["email"] = user.email
        AccountContact.objects.filter(pk=contact.pk).update(**values)


def update_profile(user_profile: UserProfile, values: ExistingUser, changed: set[str]) -> None:
    """
    Save what changed of a user's place in an account.

    :param user_profile: Their profile in the account.
    :param values: The new values.
    :param changed: The names of those that changed.
    """
    changed_profile_fields = changed.intersection(PROFILE_FIELDS)
    if not changed_profile_fields:
        return
    for name in changed_profile_fields:
        setattr(user_profile, name, getattr(values, name))
    user_profile.save()
    if "is_test" in changed:
        # a test contact's emails are never sent.
        contacts = AccountContact.objects.filter(account=user_profile.account, email__iexact=user_profile.user.email)
        contacts.update(is_test=user_profile.is_test)


def check_superuser_remains(user: User) -> None:
    """
    Check that the platform keeps a superuser who can sign in, after one is changed.

    :param user: A user who was an active superuser, with the new values, not yet saved.
    :raises UserRefusedError: If nobody else is one.
    """
    if user.is_superuser and user.is_active:
        return
    others = User.objects.filter(is_superuser=True, is_active=True).exclude(pk=user.pk)
    if not others.exists():
        raise UserRefusedError(_("This is the platform's only active superuser. Make someone else a superuser first."))


def set_user_fields(user: User, values: ExistingUser, changed: set[str], acting_user: User) -> None:
    """
    Check what changed of a user, and set it.

    :param user: The user, who isn't saved.
    :param values: Their new values.
    :param changed: The names of those that changed.
    :param acting_user: The user who changes them.
    :raises UserRefusedError: If a value is invalid, or only a superuser may set it.
    """
    was_active_superuser = user.is_superuser and user.is_active
    for name in PERSON_FIELDS:
        setattr(user, name, getattr(values, name))
    check_person(user, changed)
    if "role" in changed:
        change_role(user, values.role, acting_user)
    if "is_active" in changed:
        user.is_active = values.is_active
    if was_active_superuser:
        check_superuser_remains(user)
    if "password" in changed:
        change_password(user, values.password)


def save_user(user: User, user_profile: Optional[UserProfile], values: ExistingUser, acting_user: User) -> set[str]:
    """
    Save the changes to a user.

    :param user: The user, whom the acting user may find.
    :param user_profile: Their profile in the account that the page shows, if any.
    :param values: Their new values.
    :param acting_user: The user who changes them.
    :returns: The names of the fields that changed.
    :raises UserRefusedError: If the acting user may not change one of them, or it is invalid.
    """
    current = existing_values(user, user_profile)
    changed = {name for name in ExistingUser.model_fields if getattr(values, name) != getattr(current, name)}
    if not changed:
        return changed
    if changed & locked_fields(user, user_profile, acting_user):
        raise UserRefusedError(_("You can't change some of these values."))
    if "language" in changed and values.language not in dict(settings.LANGUAGES):
        raise UserRefusedError(_("Invalid request."))

    old_email = user.email
    set_user_fields(user, values, changed, acting_user)
    try:
        with transaction.atomic():
            if changed.difference(PROFILE_FIELDS):
                user.save()
            if changed.intersection(PERSON_FIELDS):
                update_contacts(user, old_email)
            if user_profile is not None:
                user_profile.user = user
                update_profile(user_profile, values, changed)
    except IntegrityError as e:
        # e.g. someone else took the email address since it was checked. Its message may have the address.
        logger.warning("user %s could not change user %s: %s", acting_user.pk, user.pk, type(e).__name__)
        raise UserRefusedError(_("The user could not be saved.")) from e
    # the names of the fields, never their values.
    logger.info("user %s changed user %s: %s", acting_user.pk, user.pk, ", ".join(sorted(changed)))
    return changed


def saved_detail(user: User, acting_user: User, account_number: str) -> UserDetail:
    """
    Return a user who was just saved, as the page shows them.

    :param user: The user.
    :param acting_user: The user who changed them.
    :param account_number: The number of the account to show them in, or empty.
    :returns: Their values, as the database has them, and what the acting user may change now.
    """
    user = User.objects.get(pk=user.pk)
    if user.pk == acting_user.pk:
        # a superuser may have changed their own role.
        acting_user = user
    return user_detail(user, acting_user, account_number)


def user_not_found_response() -> http.JsonResponse:
    """
    The response for a user whom the signed-in user may not find.

    :returns: A 404 that doesn't say whether the user exists.
    """
    message = _("This user doesn't exist, or isn't in an account that you administer.")
    return errors_response(message, status=HTTPStatus.NOT_FOUND)


class FindUsersView(SmarterAuthenticatedNeverCachedWebView):
    """The users that the Users page suggests as the user types."""

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return the users that match the text in the body.

        :param request: The request, whose body is a :class:`~smarter.apps.core.account.api.web.contract.FindUsersRequest`.
        :returns: A :class:`~smarter.apps.core.account.api.web.contract.FoundUsers`, as JSON, or 403 for a user who is
            neither staff nor a superuser.
        """
        acting_user = get_resolved_user(request.user)
        if not isinstance(acting_user, User) or not may_add_users(acting_user):
            return errors_response(_("Only staff can change users."), status=HTTPStatus.FORBIDDEN)
        try:
            body = FindUsersRequest.model_validate(json.loads(request.body or b"{}"))
        except (ValueError, ValidationError) as e:
            logger.warning("invalid body from user %s: %s", acting_user.pk, type(e).__name__)
            return errors_response(_("Invalid request."))
        found = find_users(acting_user, body.text[:MAX_FILTER_LENGTH])
        return http.JsonResponse(found.to_json(), status=HTTPStatus.OK)


class UserEditorView(SmarterAuthenticatedNeverCachedWebView):
    """
    A user to show on the Users page (``GET``), and saving them (``POST``).

    Both answer 403 to a user who is neither staff nor a superuser, and 404 for a user whom they may not find.
    """

    http_method_names = ["get", "post"]

    def get(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return a user.

        :param request: The request, whose ``user`` is their id, or empty for the signed-in user, and whose ``account``
            may be the number of one of their accounts.
        :returns: A :class:`~smarter.apps.core.account.api.web.contract.UserDetail`, as JSON.
        """
        acting_user = get_resolved_user(request.user)
        if not isinstance(acting_user, User) or not may_add_users(acting_user):
            return errors_response(_("Only staff can change users."), status=HTTPStatus.FORBIDDEN)
        user_id = request.GET.get("user", "") or str(acting_user.pk)
        if not user_id.isdecimal():
            return user_not_found_response()
        user = users_to_find(acting_user).filter(pk=int(user_id)).first()
        if user is None:
            return user_not_found_response()
        detail = user_detail(user, acting_user, request.GET.get("account", ""))
        return http.JsonResponse(detail.to_json(), status=HTTPStatus.OK)

    def post(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Save the user in the body, a :class:`~smarter.apps.core.account.api.web.contract.SaveUserRequest`.

        :param request: The request.
        :returns: The user as they are now, or 400 with why they can't be saved.
        """
        acting_user = get_resolved_user(request.user)
        if not isinstance(acting_user, User) or not may_add_users(acting_user):
            return errors_response(_("Only staff can change users."), status=HTTPStatus.FORBIDDEN)
        try:
            body = SaveUserRequest.model_validate(json.loads(request.body or b"{}"))
        except (ValueError, ValidationError) as e:
            # the error's text has the input, which may have a password.
            logger.warning("invalid body from user %s: %s", acting_user.pk, type(e).__name__)
            return errors_response(_("Invalid request."))
        user = users_to_find(acting_user).filter(pk=body.id).first()
        if user is None:
            return user_not_found_response()
        user_profile = None
        if body.account_number:
            profiles = UserProfile.objects.filter(user=user, account__in=accounts_to_add_to(acting_user).order_by())
            user_profile = profiles.filter(account__account_number=body.account_number).first()
            if user_profile is None:
                return user_not_found_response()
        try:
            changed = save_user(user, user_profile, body.user.stripped(), acting_user)
        except UserRefusedError as e:
            return errors_response(str(e))
        if "password" in changed and user.pk == acting_user.pk:
            # a new password ends the user's sessions, except this one.
            update_session_auth_hash(request, user)
        detail = saved_detail(user, acting_user, body.account_number)
        return http.JsonResponse(detail.to_json(), status=HTTPStatus.OK)


__all__ = [
    "FindUsersView",
    "UserEditorView",
    "UserRefusedError",
    "may_change",
    "may_remove_from_accounts",
    "user_detail",
    "user_not_found_response",
    "users_to_find",
]
