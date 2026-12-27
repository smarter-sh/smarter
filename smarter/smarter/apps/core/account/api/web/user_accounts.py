"""
Add a user to an account, or remove them from one, on the Users page: ``/api/web/account/user-accounts/``.

People change departments, take another course, or leave. A user's accounts then have to change, although the user stays
the same. Removing someone from an account deletes what they own there, so this api first reports what would be lost.

**What it provides**

- ``GET user-accounts/?user=<id>&account=<number>``: what removing the user from the account would delete, or why they
  can't be removed. The page shows it before it asks for confirmation.
- ``POST user-accounts/``: add the user to an account, or remove them from one. The body is a
  :class:`~smarter.apps.core.account.api.web.contract.ChangeUserAccountRequest`.

**How it works**

A user is added with ``manage.py create_user``, as on the Add New User page, so they are sent the account's welcome
email.

Removing a user deletes the resources that they own in the account: see
:mod:`smarter.apps.core.account.membership.leave_account`. If there are any, the request is refused unless
``deleteOwned`` is true. It is always refused if someone else's resources use one of them, or if one runs in the
cloud: those must be deleted first.

**Rules**

- A superuser changes the accounts of anyone. A staff user changes those of the users whom they may change
  (:func:`~smarter.apps.core.account.api.web.user_editor.may_change`), and only for accounts to which they belong
  themselves.
- Nobody is removed from their only account. The next time that they signed in, Smarter would add them to the
  platform's default one.
- A staff user doesn't remove themselves from an account.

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

from smarter.apps.core.account.membership.leave_account import (
    leave_account,
    owned_in_account,
    resources_in_the_way,
)
from smarter.apps.core.account.membership.new_users import run_create_user
from smarter.apps.core.account.models import (
    Account,
    User,
    UserProfile,
    get_resolved_user,
)
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .administered_accounts import (
    accounts_to_add_to,
    may_add_users,
)
from .contract import (
    ChangeUserAccountRequest,
    LeavingAccount,
    OwnedResourceCount,
)
from .user_editor import (
    UserRefusedError,
    may_change,
    may_remove_from_accounts,
    user_detail,
    user_not_found_response,
    users_to_find,
)
from .views import errors_response

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

MAX_NAMED_RESOURCES = 10
"""The largest number of resources that the message of a refused removal names."""


def in_the_way_message(names: list[str]) -> str:
    """
    Return the message that lists the resources that prevent a user's removal from an account.

    :param names: The kinds and names of the resources, at least one. The message names the first
        :data:`MAX_NAMED_RESOURCES`.
    :returns: The message, in the signed-in user's language.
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
    Return what removing a user from an account would do.

    :param user_profile: The user's profile in the account.
    :returns: What would be deleted, and the reason why the removal is refused, if it is.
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
    :param acting_user: The user who adds them, and who is allowed to.
    :raises UserRefusedError: If the user is in the account already, is inactive or has no email address, or if the
        command fails.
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
    Remove a user from an account, and delete what they own there.

    :param user: The user.
    :param account: The account.
    :param acting_user: The user who removes them.
    :param delete_owned: Whether the acting user agreed to delete what the user owns in the account.
    :raises UserRefusedError: If the user isn't in the account or can't be removed from it, or if they own something
        there that the acting user didn't agree to delete.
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
    Return the user whose accounts are to be changed, if the signed-in user may change them.

    :param acting_user: The signed-in user.
    :param user_id: The user's id.
    :returns: The user. None if they don't exist or the signed-in user may not change them, which the caller can't
        tell apart.
    """
    user = users_to_find(acting_user).filter(pk=user_id).first()
    if user is None or not may_change(user, acting_user):
        return None
    return user


def change_account(user: User, account: Account, acting_user: User, body: ChangeUserAccountRequest) -> None:
    """
    Add a user to an account, or remove them from it, as the request says.

    :param user: The user.
    :param account: The account.
    :param acting_user: The user who makes the change.
    :param body: The request, whose ``action`` is ``add`` or ``remove``.
    :raises UserRefusedError: If the change is refused.
    """
    if body.action == "add":
        add_to_account(user, account, acting_user)
    else:
        remove_from_account(user, account, acting_user, body.delete_owned)


class UserAccountsView(SmarterAuthenticatedNeverCachedWebView):
    """
    Preview a user's removal from an account (``GET``), and add a user to an account or remove them from one (``POST``).

    Route: ``/api/web/account/user-accounts/``. Both need a staff user or a superuser, and answer ``403`` to anyone
    else. They answer ``404`` for a user whom the signed-in user may not change, and for an account to which they may
    not add users.

    ``GET`` changes nothing, and also reports a removal that would be refused, with the reason. ``POST`` answers
    ``400``, with the reason, for a change that is refused.
    """

    http_method_names = ["get", "post"]

    def get(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return what removing a user from an account would delete.

        :param request: The request, whose query parameters are ``user``, the user's id, and ``account``, the
            account's number.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A :class:`~smarter.apps.core.account.api.web.contract.LeavingAccount`, as JSON; or ``403`` or
            ``404``.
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
        Add a user to an account, or remove them from it.

        :param request: The request, whose body is a
            :class:`~smarter.apps.core.account.api.web.contract.ChangeUserAccountRequest`.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The user after the change, a :class:`~smarter.apps.core.account.api.web.contract.UserDetail`, as
            JSON; ``400``, with the reason, if the change is refused; or ``403`` or ``404``.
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
