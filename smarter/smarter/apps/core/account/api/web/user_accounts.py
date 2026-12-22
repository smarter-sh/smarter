"""
The accounts that a user belongs to, on the Users page: ``/api/web/account/user-accounts/``.

- ``GET user-accounts/``: what taking the user whose id is ``user`` out of the account whose number is ``account`` would
  delete, or why they can't be taken out of it. The page shows it before it asks.
- ``POST user-accounts/``: add a user to an account, or remove them from one, a
  :class:`~smarter.apps.core.account.api.web.contract.ChangeUserAccountRequest`.

Who may do it follows the page's own rules (:mod:`smarter.apps.core.account.api.web.user_editor`): a superuser, for anyone and
any account, and a staff user, for those whom they may change, and the accounts that they belong to themselves.

A user is added by ``manage.py create_user``, as on the Add New User page, so they are sent the account's welcome email.
Removing one deletes what they own in the account (:mod:`smarter.apps.core.account.utils.leave_account`), so a request that
doesn't say so is refused if there is anything. Nobody is removed from their only account: the next time that they signed
in, they would be given the platform's default one.

This endpoint is part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from http import HTTPStatus
from typing import Optional

from django import http
from django.core.management import CommandError
from django.db.models import ProtectedError
from django.utils.translation import gettext as _
from pydantic import ValidationError

from smarter.apps.core.account.api.web.administered_accounts import (
    accounts_to_add_to,
    may_add_users,
)
from smarter.apps.core.account.api.web.contract import (
    ChangeUserAccountRequest,
    LeavingAccount,
    OwnedResourceCount,
)
from smarter.apps.core.account.api.web.user_editor import (
    UserRefusedError,
    may_change,
    may_remove_from_accounts,
    user_detail,
    user_not_found_response,
    users_to_find,
)
from smarter.apps.core.account.api.web.views import errors_response
from smarter.apps.core.account.models import (
    Account,
    User,
    UserProfile,
    get_resolved_user,
)
from smarter.apps.core.account.utils.leave_account import (
    leave_account,
    owned_in_account,
    resources_in_the_way,
)
from smarter.apps.core.account.utils.new_users import run_create_user
from smarter.lib import json, logging
from smarter.lib.django.views import SmarterAuthenticatedNeverCachedWebView
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

MAX_NAMED_RESOURCES = 10
"""The most resources that a refusal names."""


def in_the_way_message(names: list[str]) -> str:
    """
    Say which resources keep a user in an account.

    :param names: Their kinds and names. There is at least one.
    :returns: The message, in the session's language.
    """
    named = ", ".join(names[:MAX_NAMED_RESOURCES])
    if len(names) > MAX_NAMED_RESOURCES:
        named = f"{named}, ..."
    message = _(
        "The user owns resources in this account that other people's resources use, or that run in the cloud: %(names)s. Delete them first."
    )
    return message % {"names": named}


def leaving_account(user_profile: UserProfile) -> LeavingAccount:
    """
    Return what taking a user out of an account would do.

    :param user_profile: Their profile in the account.
    :returns: What it would delete, or why it is refused.
    """
    names = resources_in_the_way(user_profile)
    refusal = in_the_way_message(names) if names else ""
    owned = []
    for item in owned_in_account(user_profile):
        owned.append(OwnedResourceCount(name=item.name, count=item.count))
    return LeavingAccount(refusal=refusal, owned=owned)


def add_to_account(user: User, account: Account, acting_user: User) -> None:
    """
    Add a user to an account.

    :param user: The user.
    :param account: The account.
    :param acting_user: The user who adds them, who may.
    :raises UserRefusedError: If they are in it already, or can't be added.
    """
    if UserProfile.objects.filter(user=user, account=account).exists():
        raise UserRefusedError(_("The user is already in this account."))
    if not user.is_active:
        raise UserRefusedError(_("This user is inactive."))
    if not user.email:
        raise UserRefusedError(_("The user has no email address, which an account needs. Save one first."))
    try:
        run_create_user(
            account_number=str(account.account_number),
            username=user.username,
            email=user.email,
            first_name=user.first_name,
            last_name=user.last_name,
            keep_existing=True,
        )
    except CommandError as e:
        # its message may name the user, so neither the log nor the response has it.
        logger.warning(
            "user %s could not add user %s to account %s: %s", acting_user.pk, user.pk, account.pk, type(e).__name__
        )
        raise UserRefusedError(_("The user could not be added to this account.")) from e
    logger.info("user %s added user %s to account %s", acting_user.pk, user.pk, account.pk)


def remove_from_account(user: User, account: Account, acting_user: User, delete_owned: bool) -> None:
    """
    Remove a user from an account.

    :param user: The user.
    :param account: The account.
    :param acting_user: The user who removes them.
    :param delete_owned: Whether the acting user agreed to delete what the user owns there.
    :raises UserRefusedError: If they can't be removed, or own something that the acting user didn't agree to delete.
    """
    user_profile = UserProfile.objects.filter(user=user, account=account).first()
    if user_profile is None:
        raise UserRefusedError(_("The user isn't in this account."))
    if not may_remove_from_accounts(user, acting_user):
        raise UserRefusedError(_("You can't remove the user from this account."))
    leaving = leaving_account(user_profile)
    if leaving.refusal:
        raise UserRefusedError(leaving.refusal)
    if leaving.owned and not delete_owned:
        raise UserRefusedError(_("The user owns resources in this account, which would be deleted."))
    try:
        leave_account(user_profile)
    except ProtectedError as e:
        logger.warning("user %s could not remove user %s from account %s", acting_user.pk, user.pk, account.pk)
        raise UserRefusedError(_("Something else uses the user's resources in this account.")) from e
    total = sum(item.count for item in leaving.owned)
    logger.info(
        "user %s removed user %s from account %s, with %s resources", acting_user.pk, user.pk, account.pk, total
    )


def user_to_change(acting_user: User, user_id: int) -> Optional[User]:
    """
    Return the user whose accounts another may change.

    :param acting_user: The other.
    :param user_id: The user's id.
    :returns: The user, or None if there is none, or the acting user may not change them, which read the same.
    """
    user = users_to_find(acting_user).filter(pk=user_id).first()
    if user is None or not may_change(user, acting_user):
        return None
    return user


def change_account(user: User, account: Account, acting_user: User, body: ChangeUserAccountRequest) -> None:
    """
    Add a user to an account, or remove them from it.

    :param user: The user.
    :param account: The account.
    :param acting_user: The user who does it.
    :param body: The request, which says which.
    :raises UserRefusedError: If it is refused.
    """
    if body.action == "add":
        add_to_account(user, account, acting_user)
    else:
        remove_from_account(user, account, acting_user, body.delete_owned)


class UserAccountsView(SmarterAuthenticatedNeverCachedWebView):
    """
    What removing a user from an account would do (``GET``), and adding or removing them (``POST``).

    Both answer 403 to a user who is neither staff nor a superuser, and 404 for a user or an account that they may not
    change.
    """

    http_method_names = ["get", "post"]

    def get(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return what removing a user from an account would delete.

        :param request: The request, whose ``user`` is the user's id, and whose ``account`` is the account's number.
        :returns: A :class:`~smarter.apps.core.account.api.web.contract.LeavingAccount`, as JSON.
        """
        acting_user = get_resolved_user(request.user)
        if not isinstance(acting_user, User) or not may_add_users(acting_user):
            return errors_response(_("Only staff can change users."), status=HTTPStatus.FORBIDDEN)
        user_id = request.GET.get("user", "")
        if not user_id.isdecimal():
            return user_not_found_response()
        user = user_to_change(acting_user, int(user_id))
        if user is None:
            return user_not_found_response()
        profiles = UserProfile.objects.filter(user=user, account__in=accounts_to_add_to(acting_user).order_by())
        user_profile = profiles.filter(account__account_number=request.GET.get("account", "")).first()
        if user_profile is None:
            return user_not_found_response()
        return http.JsonResponse(leaving_account(user_profile).to_json(), status=HTTPStatus.OK)

    def post(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Add the user in the body to an account, or remove them from it.

        :param request: The request, whose body is a
            :class:`~smarter.apps.core.account.api.web.contract.ChangeUserAccountRequest`.
        :returns: The user as they are now, a :class:`~smarter.apps.core.account.api.web.contract.UserDetail`, as JSON, or
            400 with why it is refused.
        """
        acting_user = get_resolved_user(request.user)
        if not isinstance(acting_user, User) or not may_add_users(acting_user):
            return errors_response(_("Only staff can change users."), status=HTTPStatus.FORBIDDEN)
        try:
            body = ChangeUserAccountRequest.model_validate(json.loads(request.body or b"{}"))
        except (ValueError, ValidationError) as e:
            logger.warning("invalid body from user %s: %s", acting_user.pk, type(e).__name__)
            return errors_response(_("Invalid request."))
        user = user_to_change(acting_user, body.id)
        if user is None:
            return user_not_found_response()
        account = accounts_to_add_to(acting_user).filter(account_number=body.account_number).first()
        if account is None:
            message = _("This account doesn't exist, or you don't administer it.")
            return errors_response(message, status=HTTPStatus.NOT_FOUND)
        try:
            change_account(user, account, acting_user, body)
        except UserRefusedError as e:
            return errors_response(str(e))
        detail = user_detail(user, acting_user, body.shown_account_number)
        return http.JsonResponse(detail.to_json(), status=HTTPStatus.OK)


__all__ = ["UserAccountsView"]
