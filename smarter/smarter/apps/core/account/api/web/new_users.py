"""
The Add New User page's api, under the console's account api, ``/api/web/account/new-users/``.

- ``GET new-users/``: what the user may do there: the account that the page starts with, and the roles they may give.
  ``account`` is the number of the one that a link names. The page finds the others as the user types, with
  :mod:`smarter.apps.core.account.api.web.administered_accounts`: it never receives a list of every account.
- ``POST new-users/``: check, or add, up to :data:`MAX_NEW_USERS` users of one account. With ``dryRun``, nothing is
  saved: each result says what adding the user would do.

Only a staff user or a superuser may call it. A superuser adds users to any account, and may make them superusers. A
staff user adds them to the accounts that they belong to themselves, and may make them staff.

It never changes an existing user. Someone whose username and email address are both the new user's is added to the
account, with their own name, password and role. What the row says of the account itself, that they administer it or are
a test user there, applies to them too. If only one of them is, the row is refused: it is someone else.

Each user is added by ``manage.py create_user``, in a transaction of their own, so one that is refused doesn't stop the
others. The welcome email is sent while the request waits, so the page adds a class a few users at a time. The bodies
and responses are the models of :mod:`smarter.apps.core.account.api.web.contract`.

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

from smarter.apps.core.account.api.web.administered_accounts import (
    account_choice,
    accounts_to_add_to,
    may_add_users,
)
from smarter.apps.core.account.api.web.contract import (
    NewUser,
    NewUserResult,
    NewUsersOptions,
    NewUsersRequest,
    NewUsersResponse,
)
from smarter.apps.core.account.api.web.views import errors_response
from smarter.apps.core.account.const import MAX_NEW_USERS
from smarter.apps.core.account.models import (
    Account,
    User,
    UserProfile,
    get_resolved_user,
)
from smarter.apps.core.account.utils.new_users import (
    UserConflictError,
    matching_user,
    run_create_user,
)
from smarter.lib import json, logging
from smarter.lib.django import waffle
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.views import SmarterAuthenticatedNeverCachedWebView
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


class NewUserRefusedError(Exception):
    """A user who can't be added, with why, in the session's language."""


def check_names(new_user: NewUser) -> None:
    """
    Check that a new user has a valid username, email address and name.

    :param new_user: The new user.
    :raises NewUserRefusedError: If one is missing, invalid or too long.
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
    Check that the acting user may give a new user their role.

    :param new_user: The new user.
    :param acting_user: The user who adds them.
    :raises NewUserRefusedError: If only a superuser may.
    """
    if new_user.role == "superuser" and not acting_user.is_superuser:
        raise NewUserRefusedError(_("Only a superuser can add a superuser."))


def check_password(new_user: NewUser) -> None:
    """
    Check a new user's password, if they are given one, with Django's password validators.

    :param new_user: The new user.
    :raises NewUserRefusedError: If a validator refuses it.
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
    Return the existing user that a new user is, if any.

    :param new_user: The new user.
    :param acting_user: The user who adds them. Only a superuser is told another user's username.
    :returns: The user, or None for someone who has no user yet.
    :raises NewUserRefusedError: If the username or the email address is someone else's, or the user is inactive.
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
    Refuse to give an existing user a role that they don't have: the page never changes one.

    :param new_user: The new user.
    :param existing: The existing user that they are.
    :raises NewUserRefusedError: If the role is more than the user's own.
    """
    if new_user.role == "user" or existing.is_superuser:
        return
    if new_user.role == "staff" and existing.is_staff:
        return
    raise NewUserRefusedError(_("This user exists already, and their role can't be changed here."))


def check_new_user(new_user: NewUser, account: Account, acting_user: User) -> NewUserResult:
    """
    Say what adding a user to an account would do.

    :param new_user: The new user.
    :param account: The account.
    :param acting_user: The user who adds them.
    :returns: ``new``, ``existing`` or ``member``.
    :raises NewUserRefusedError: If they can't be added.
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
    Add a user to an account, with ``manage.py create_user``.

    :param new_user: The new user.
    :param account: The account.
    :param acting_user: The user who adds them.
    :param language: The language of a new user's emails.
    :returns: ``created``, ``added``, or ``member`` for a user who was in the account already.
    :raises NewUserRefusedError: If they can't be added.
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
    Check or add one user of a request.

    :param new_user: The new user.
    :param account: The account.
    :param acting_user: The user who adds them.
    :param body: The request, which says whether to save anything.
    :returns: The result: ``refused``, with why, if they can't be added.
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
    What the Add New User page may do (``GET``), and checking or adding users (``POST``).

    Both answer 403 to a user who is neither staff nor a superuser.
    """

    http_method_names = ["get", "post"]

    def first_account(self, user: User, account_number: str) -> Optional[Account]:
        """
        Return the account that the page starts with.

        :param user: The user, who may add users.
        :param account_number: The number of the account that a link names, or empty.
        :returns: That account, or else the first one, by its id, that they may add users to. None if there is none.
        """
        accounts = accounts_to_add_to(user)
        named = accounts.filter(account_number=account_number).first()
        if named is not None:
            return named
        return accounts.order_by("pk").first()

    def get(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return the account to start with, and the roles that the user may choose.

        :param request: The request, whose ``account`` may be the number of an account.
        :returns: A :class:`~smarter.apps.core.account.api.web.contract.NewUsersOptions`, as JSON.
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
            sends_password_email=waffle.switch_is_active(SmarterWaffleSwitches.ENABLE_NEW_USER_PASSWORD_EMAIL),
            max_users=MAX_NEW_USERS,
        )
        return http.JsonResponse(options.to_json(), status=HTTPStatus.OK)

    def post(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Check or add the users in the body, a :class:`~smarter.apps.core.account.api.web.contract.NewUsersRequest`.

        :param request: The request.
        :returns: A :class:`~smarter.apps.core.account.api.web.contract.NewUsersResponse`, as JSON, with a result for
            each user, in the same order; or 400 for an invalid body, or 404 for an account that the user may not
            add users to.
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
