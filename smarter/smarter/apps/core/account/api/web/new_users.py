"""
The Add New User page's api: check users before they are added to an account, and add them.

A new term starts, and an instructor has a list of 30 students. Or a colleague joins a department, and needs access
today. The Add New User page serves both: it accepts one person or a whole class, and this api can check every row
before it adds anyone.

**What it provides**

- ``GET /api/web/account/new-users/``: the account with which the page starts, and what the signed-in user may do,
  such as add superusers. The ``account`` query parameter is the number of the account that a link names. The page
  finds other accounts with :mod:`smarter.apps.core.account.api.web.administered_accounts`, because it never receives
  a list of every account.
- ``POST`` to the same path: check, or add, up to :data:`~smarter.apps.core.account.const.MAX_NEW_USERS` users of one
  account. With ``dryRun``, nothing is saved, and each result says what adding the user would do.

**How it works**

For example, an instructor adds the students of a class. The page first posts them with ``dryRun``, and shows which
are ``new``, which have a user already (``existing``), which are in the account already (``member``) and which are
``refused``. It then posts them without it. :func:`add_new_user` adds each one with ``manage.py create_user``, in a
transaction of its own, so a user who is refused doesn't prevent the others from being added. The request waits while
the welcome emails are sent, so the page posts a class a few users at a time.

**Existing users**

An existing user is never changed. A row whose username and email address both belong to the same user adds that user
to the account, and they keep their name, password and role. The row's account settings, ``isAccountAdmin`` and
``isTest``, do apply to them, in this account. If only the username or only the email address matches, the row is
about someone else, and is refused.

**Rules**

Only a staff user or a superuser may call the endpoint. A superuser adds users to any account, and may make them
superusers. A staff user adds them to the accounts to which they belong themselves, and may make them staff.

This endpoint is part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from http import HTTPStatus
from typing import Optional

from django import http
from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.management import CommandError
from django.utils.translation import gettext as _
from pydantic import ValidationError

from smarter.apps.core.account.const import MAX_NEW_USERS
from smarter.apps.core.account.membership.new_users import (
    UserConflictError,
    matching_user,
    run_create_user,
)
from smarter.apps.core.account.models import (
    Account,
    User,
    UserProfile,
    get_resolved_user,
)
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.lib import json, logging
from smarter.lib.django import waffle
from smarter.lib.django.validators import SmarterValidator

from .administered_accounts import (
    account_choice,
    accounts_to_add_to,
    may_add_users,
)
from .contract import (
    NewUser,
    NewUserResult,
    NewUsersOptions,
    NewUsersRequest,
    NewUsersResponse,
)
from .views import errors_response

logger = logging.getSmarterLogger(__name__, any_switches=[waffle.SmarterWaffleSwitches.ACCOUNT_LOGGING])


class NewUserRefusedError(Exception):
    """
    A user who can't be added to the account.

    Its message is the reason, in the signed-in user's language.

    The functions that validate a new user raise it, for example when the email address belongs to a user with another
    username. :func:`new_user_result` catches it, and the message becomes that of the user's ``refused`` result, so
    the request goes on with the next user.
    """


def check_names(new_user: NewUser) -> None:
    """
    Validate a new user's username, email address and name.

    :param new_user: The new user.
    :raises NewUserRefusedError: If one of them is missing, invalid or too long.
    """
    if not new_user.email or not new_user.first_name or not new_user.last_name:
        raise NewUserRefusedError(_("Enter an email address, a first name and a last name."))
    if not new_user.username:
        raise NewUserRefusedError(_("Enter a username."))
    if not SmarterValidator.is_valid_email(new_user.email):
        raise NewUserRefusedError(_("The email address isn't valid."))
    candidate = User(
        username=new_user.username,
        email=new_user.email,
        first_name=new_user.first_name,
        last_name=new_user.last_name,
    )
    try:
        candidate.clean_fields(exclude=["password"])
    except DjangoValidationError as e:
        raise NewUserRefusedError(" ".join(e.messages)) from e


def check_role(new_user: NewUser, acting_user: User) -> None:
    """
    Check that a user may give a new user their role.

    :param new_user: The new user.
    :param acting_user: The user who adds them.
    :raises NewUserRefusedError: If the role is ``superuser`` and the acting user isn't one.
    """
    if new_user.role == "superuser" and not acting_user.is_superuser:
        raise NewUserRefusedError(_("Only a superuser can add a superuser."))


def check_password(new_user: NewUser) -> None:
    """
    Validate a new user's password with Django's password validators.

    A new user doesn't need one.

    :param new_user: The new user.
    :raises NewUserRefusedError: If a validator refuses the password.
    """
    if not new_user.password:
        return
    candidate = User(
        username=new_user.username,
        email=new_user.email,
        first_name=new_user.first_name,
        last_name=new_user.last_name,
    )
    try:
        validate_password(new_user.password, user=candidate)
    except DjangoValidationError as e:
        raise NewUserRefusedError(" ".join(e.messages)) from e


def find_existing_user(new_user: NewUser, acting_user: User) -> Optional[User]:
    """
    Return the existing user who has a new user's username and email address, if there is one.

    :param new_user: The new user.
    :param acting_user: The user who adds them. If the email address belongs to a user with another username, only a
        superuser is told that username.
    :returns: The existing user, or None if both the username and the email address are free.
    :raises NewUserRefusedError: If only one of the two belongs to an existing user, or if the existing user is
        inactive.
    """
    try:
        existing = matching_user(new_user.username, new_user.email)
    except UserConflictError as e:
        if e.field == "username":
            raise NewUserRefusedError(
                _("This username belongs to a user with another email address. Choose another username.")
            ) from e
        if acting_user.is_superuser:
            message = _("This email address belongs to the user %(username)s. Enter that username to add them.")
            raise NewUserRefusedError(message % {"username": e.user.username}) from e
        raise NewUserRefusedError(
            _("This email address belongs to a user with another username. Enter their username to add them.")
        ) from e
    if existing is not None and not existing.is_active:
        raise NewUserRefusedError(_("This user is inactive."))
    return existing


def check_existing_role(new_user: NewUser, existing: User) -> None:
    """
    Refuse a role that an existing user doesn't have already, because the page never changes a user's role.

    :param new_user: The new user.
    :param existing: The existing user with the same username and email address.
    :raises NewUserRefusedError: If the new user's role grants more than the existing user's.
    """
    if new_user.role == "user" or existing.is_superuser:
        return
    if new_user.role == "staff" and existing.is_staff:
        return
    raise NewUserRefusedError(_("This user exists already, and their role can't be changed here."))


def check_new_user(new_user: NewUser, account: Account, acting_user: User) -> NewUserResult:
    """
    Check a user, and return what adding them to an account would do.

    Nothing is saved.

    :param new_user: The new user.
    :param account: The account.
    :param acting_user: The user who adds them.
    :returns: ``new`` for someone who has no user yet, ``existing`` for a user who would join the account, or
        ``member`` for one who is in it already.
    :raises NewUserRefusedError: If the user can't be added.
    """
    check_names(new_user)
    check_role(new_user, acting_user)
    existing = find_existing_user(new_user, acting_user)
    if existing is None:
        check_password(new_user)
        return NewUserResult(status="new", message="")
    check_existing_role(new_user, existing)
    if UserProfile.objects.filter(user=existing, account=account).exists():
        return NewUserResult(status="member", message="")
    return NewUserResult(status="existing", message="")


def add_new_user(new_user: NewUser, account: Account, acting_user: User, language: str) -> NewUserResult:
    """
    Add a user to an account with ``manage.py create_user``, unless they are in it already.

    :param new_user: The new user.
    :param account: The account.
    :param acting_user: The user who adds them.
    :param language: The language of a new user, in which their emails are written.
    :returns: ``created`` for a new user, ``added`` for an existing one, or ``member`` for one who was in the account
        already.
    :raises NewUserRefusedError: If the user can't be added.
    """
    checked = check_new_user(new_user, account, acting_user)
    if checked.status == "member":
        return checked
    try:
        run_create_user(
            account_number=str(account.account_number),
            username=new_user.username,
            email=new_user.email,
            first_name=new_user.first_name,
            last_name=new_user.last_name,
            password=new_user.password,
            is_admin=new_user.role == "staff",
            is_superuser=new_user.role == "superuser",
            language=language,
            keep_existing=True,
            is_account_admin=new_user.is_account_admin,
            is_test=new_user.is_test,
            send_password_email=new_user.send_password_email,
        )
    except CommandError as e:
        # its message may name the user or wrap a database error, so neither the log nor the response has it.
        logger.warning("user %s could not add a user to account %s: %s", acting_user.pk, account.pk, type(e).__name__)
        raise NewUserRefusedError(_("The user could not be created.")) from e
    logger.info(
        "user %s added a user to account %s, with the role %s: %s",
        acting_user.pk,
        account.pk,
        new_user.role,
        checked.status,
    )
    if checked.status == "existing":
        return NewUserResult(status="added", message="")
    return NewUserResult(status="created", message="")


def new_user_result(new_user: NewUser, account: Account, acting_user: User, body: NewUsersRequest) -> NewUserResult:
    """
    Check or add one of a request's users, and return the result.

    An unexpected failure is logged and reported as ``refused``, so that the response still has the results of the
    other users.

    :param new_user: The new user.
    :param account: The account.
    :param acting_user: The user who adds them.
    :param body: The request, which has ``dry_run`` and the language.
    :returns: The result of :func:`check_new_user` or :func:`add_new_user`, or ``refused`` with the reason.
    """
    new_user = new_user.stripped()
    try:
        if body.dry_run:
            return check_new_user(new_user, account, acting_user)
        return add_new_user(new_user, account, acting_user, body.language)
    except NewUserRefusedError as e:
        return NewUserResult(status="refused", message=str(e))
    # pylint: disable=broad-except
    except Exception as e:
        # one user's unexpected failure doesn't hide what happened to the others.
        logger.error("user %s could not add a user to account %s: %s", acting_user.pk, account.pk, type(e).__name__)
        return NewUserResult(status="refused", message=_("The user could not be created."))


class NewUsersView(SmarterAuthenticatedNeverCachedWebView):
    """
    Return what the signed-in user may do on the Add New User page (``GET``), and check or add users (``POST``).

    Route: ``/api/web/account/new-users/``. Both need a staff user or a superuser, and answer ``403`` to anyone else.

    ``POST`` answers ``200`` even if users are refused: each user has a result of their own, in the order of the
    request, so the page can show what is wrong with each. ``400`` means that the body itself is invalid, and ``404``
    that the user may not add users to the account. In both cases, nobody was added.
    """

    http_method_names = ["get", "post"]

    def first_account(self, user: User, account_number: str) -> Optional[Account]:
        """
        Return the account with which the page starts.

        :param user: The user, who may add users.
        :param account_number: The number of the account that a link names, or empty.
        :returns: That account, if the user may add users to it, or else the one with the lowest id. None if there is
            no such account.
        """
        accounts = accounts_to_add_to(user)
        named = accounts.filter(account_number=account_number).first()
        if named is not None:
            return named
        return accounts.order_by("pk").first()

    def get(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return the account with which the page starts, and what the user may do.

        :param request: The request, whose ``account`` query parameter may be an account number.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A :class:`~smarter.apps.core.account.api.web.contract.NewUsersOptions`, as JSON; or ``403``.
        """
        user = get_resolved_user(request.user)
        if not isinstance(user, User) or not may_add_users(user):
            return errors_response(_("Only staff can add users."), status=HTTPStatus.FORBIDDEN)
        account = self.first_account(user, request.GET.get("account", ""))
        # two are enough to know that there is a choice.
        account_count = len(accounts_to_add_to(user)[:2])
        options = NewUsersOptions(
            account=account_choice(account) if account else None,
            can_choose_account=account_count > 1,
            can_add_superusers=user.is_superuser,
            sends_password_email=waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_NEW_USER_PASSWORD_EMAIL),
            max_users=MAX_NEW_USERS,
        )
        return http.JsonResponse(options.to_json(), status=HTTPStatus.OK)

    def post(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Check or add the users in the body.

        :param request: The request, whose body is a
            :class:`~smarter.apps.core.account.api.web.contract.NewUsersRequest`.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A :class:`~smarter.apps.core.account.api.web.contract.NewUsersResponse`, as JSON, with a result for
            each user, in the same order; ``400`` for an invalid body; ``403``; or ``404`` for an account to which the
            user may not add users.
        """
        user = get_resolved_user(request.user)
        if not isinstance(user, User) or not may_add_users(user):
            return errors_response(_("Only staff can add users."), status=HTTPStatus.FORBIDDEN)
        try:
            body = NewUsersRequest.model_validate(json.loads(request.body or b"{}"))
        except (ValueError, ValidationError) as e:
            # the error's text has the input, which may have passwords.
            logger.warning("invalid body from user %s: %s", user.pk, type(e).__name__)
            return errors_response(_("Invalid request."))
        if body.language not in dict(settings.LANGUAGES):
            return errors_response(_("Invalid request."))
        account = accounts_to_add_to(user).filter(account_number=body.account_number).first()
        if account is None:
            return errors_response(_("You can't add users to this account."), status=HTTPStatus.NOT_FOUND)
        results = []
        for new_user in body.users:
            result = new_user_result(new_user, account, user, body)
            results.append(result)
        response = NewUsersResponse(results=results)
        return http.JsonResponse(response.to_json(), status=HTTPStatus.OK)


__all__ = ["NewUserRefusedError", "NewUsersView"]
