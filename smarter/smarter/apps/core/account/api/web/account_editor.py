"""
The Account page's api, under the console's account api, ``/api/web/account/account-editor/``.

- ``GET account-editor/``: an account to show and change: the one whose number is ``account``, or else the one that the
  web console acts as. The page finds the others as the user types, with
  :mod:`smarter.apps.core.account.api.web.administered_accounts`.
- ``POST account-editor/``: save the account in the body, a :class:`~smarter.apps.core.account.api.web.contract.NewAccount`,
  whose number says which one it is. Only the values that differ from the account's own are checked and saved, so an
  old value that wouldn't be accepted today, e.g. ``USA``, doesn't stand in the way of another change.

- ``GET shared-in-use/``: what turning an account's ``useSharedResources`` off would unshare, and what uses it.

Only a staff user or a superuser may call it, and an account is changed only from above:

- A superuser changes any account.
- A staff user changes the accounts under one that they belong to. Their own is read-only to them.

  - In one that they belong to as well, they change everything but the parent, which decides whose resources its users can
    read, and whether it is active.
  - In any other, they change only ``useSharedResources``, which limits the account. The rest isn't theirs to change:
    with ``shareScope``, for one, they could give themselves its resources.

Nobody changes an account's number, nor the Smarter account's place at the top of the tree.

An account's ``parent`` and ``shareScope`` follow the rules of :mod:`smarter.apps.core.account.api.web.new_accounts`. A
staff user may not know of every account above theirs, so the response doesn't name one that they may not open.

This endpoint is part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from http import HTTPStatus
from typing import Optional

from django import http
from django.db import IntegrityError, transaction
from django.utils.translation import gettext as _
from pydantic import ValidationError
from pydantic.alias_generators import to_camel

from smarter.apps.core.account.api.web.administered_accounts import (
    accounts_below,
    accounts_to_add_to,
    accounts_to_open,
    may_add_users,
)
from smarter.apps.core.account.api.web.contract import (
    AccountDetail,
    NewAccount,
    SharedResourceInUse,
    SharedResourcesInUse,
)
from smarter.apps.core.account.api.web.new_accounts import (
    MAX_COMPANY_NAME_LENGTH,
    NewAccountRefusedError,
    check_share_scope,
    detail_error_message,
    find_parent,
)
from smarter.apps.core.account.api.web.views import errors_response
from smarter.apps.core.account.models import (
    Account,
    User,
    UserProfile,
    get_resolved_user,
)
from smarter.apps.core.account.utils.hierarchy import ancestor_ids, descendant_ids
from smarter.apps.core.account.utils.new_accounts import (
    ACCOUNT_DETAIL_FIELDS,
    SHARE_WITH_SELF,
    AccountConflictError,
    AccountDetailError,
    AccountDetails,
    check_account_details,
    check_company_name_is_free,
)
from smarter.apps.core.account.utils.shared_in_use import SharedInUse, shared_in_use
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.lib import json, logging
from smarter.lib.django.views import SmarterAuthenticatedNeverCachedWebView
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

SHARE_UNCHANGED = "unchanged"
"""The ``shareScope`` of an account that shares with one that the user couldn't choose: saving it changes nothing."""


def current_account(user: User, account_number: str) -> Optional[Account]:
    """
    Return the account that the page shows.

    :param user: The user, who may add users.
    :param account_number: The number of an account, or empty for the one that the web console acts as.
    :returns: The account, or None if there is none, or the user may not open it, which read the same.
    """
    if account_number:
        return accounts_to_open(user).filter(account_number=account_number).first()
    try:
        user_profile = UserProfile.get_cached_object(user=user)
    except UserProfile.DoesNotExist:
        return None
    if user_profile is None:
        return None
    # from the database, since the cached profile has a copy of the account.
    return Account.objects.filter(pk=user_profile.account_id).first()  # type: ignore[attr-defined]


def locked_fields(account: Account, user: User) -> set[str]:
    """
    Return the fields of an account that a user who may open it may not change.

    :param account: The account.
    :param user: The user.
    :returns: The fields' names, as :class:`~smarter.apps.core.account.api.web.contract.NewAccount` has them.
    """
    if not user.is_superuser:
        everything = set(NewAccount.model_fields)
        if account.pk not in accounts_below(user):
            return everything
        if not belongs_to(user, account):
            return everything - {"use_shared_resources"}
        return {"account_number", "parent", "is_active"}
    if account.is_root:
        # the Smarter account is the root of the tree, shares with everyone, and has nobody above it to use.
        return {"account_number", "parent", "share_scope", "use_shared_resources", "is_active"}
    return {"account_number"}


def belongs_to(user: User, account: Account) -> bool:
    """
    Whether a user belongs to an account.

    :param user: The user.
    :param account: The account.
    :returns: True if they have a profile in it.
    """
    return UserProfile.objects.filter(user=user, account=account).exists()


def note_for(account: Account, user: User) -> str:
    """
    Say why a user may change little or nothing of an account.

    :param account: The account.
    :param user: The user.
    :returns: The reason, in the session's language, or empty.
    """
    if user.is_superuser:
        return ""
    if account.pk not in accounts_below(user):
        return _(
            "You can see your own account, but not change it. A superuser can, and so can staff who belong to an account above it."
        )
    if not belongs_to(user, account):
        return _(
            "This account is under yours, but you don't belong to it. You can only change whether it uses shared resources."
        )
    return ""


def parent_values(account: Account, user: User) -> tuple[str, str]:
    """
    Return an account's parent, as the page shows it.

    :param account: The account.
    :param user: The user.
    :returns: The parent's number, and what to show instead of it. Both are empty for a top-level account. The number
        is empty for a parent that the user doesn't belong to, which they couldn't choose. It is named only if they may
        open it.
    """
    parent = account.parent
    if parent is None or parent.is_root:
        return "", ""
    if accounts_to_add_to(user).filter(pk=parent.pk).exists():
        return str(parent.account_number), ""
    if accounts_to_open(user).filter(pk=parent.pk).exists():
        return "", f"{parent.company_name} ({parent.account_number})"
    return "", _("An account that you don't administer")


def share_scope_values(account: Account, user: User) -> tuple[str, str]:
    """
    Return who an account shares its resources with, as the page shows it.

    :param account: The account.
    :param user: The user.
    :returns: The ``shareScope``, and what to call it if it is :data:`SHARE_UNCHANGED`, or empty.
    """
    share_scope = account.share_scope
    if share_scope is None:
        return "", ""
    if share_scope.pk == account.pk:
        return SHARE_WITH_SELF, ""
    if user.is_superuser:
        return str(share_scope.account_number), ""
    if share_scope.is_root:
        return SHARE_UNCHANGED, _("Every account on the platform")
    # the page offers only the accounts above the parent that the user administers, and the parent if it is one.
    if accounts_to_open(user).filter(pk=share_scope.pk).exists():
        parent_number, _label = parent_values(account, user)
        if parent_number and accounts_to_add_to(user).filter(pk=share_scope.pk).exists():
            return str(share_scope.account_number), ""
        label = _("Every account under %(name)s") % {"name": share_scope.company_name}
        return SHARE_UNCHANGED, label
    return SHARE_UNCHANGED, _("Accounts above this one, which you don't administer")


def account_detail(account: Account, user: User) -> AccountDetail:
    """
    Return an account, as the page shows it.

    :param account: The account.
    :param user: The user, who may open it.
    :returns: Its values, and which of them the user may not change.
    """
    parent, parent_label = parent_values(account, user)
    share_scope, share_scope_label = share_scope_values(account, user)
    details = {}
    for name in ACCOUNT_DETAIL_FIELDS:
        details[name] = getattr(account, name) or ""
    values = NewAccount(
        company_name=account.company_name or "",
        account_number=str(account.account_number),
        parent=parent,
        share_scope=share_scope,
        use_shared_resources=account.use_shared_resources,
        is_active=account.is_active,
        **details,
    )
    locked = [to_camel(name) for name in sorted(locked_fields(account, user))]
    return AccountDetail(
        account=values,
        locked_fields=locked,
        parent_label=parent_label,
        share_scope_label=share_scope_label,
        note=note_for(account, user),
        can_add_users=accounts_to_add_to(user).filter(pk=account.pk).exists(),
    )


def resource_in_use(use: SharedInUse, user: User) -> SharedResourceInUse:
    """
    Return a shared resource in use, with the names that a user may know.

    :param use: The resource, and what uses it.
    :param user: The user. One who isn't a superuser learns the names of what uses it only in their own accounts: an
        account's resources aren't for those above it to see.
    :returns: The resource, as the page shows it.
    """
    resource = use.resource
    readable = type(resource).objects.filter(pk=resource.pk).with_read_permission_for(user).exists()  # type: ignore[attr-defined]
    own_account_ids = set(UserProfile.objects.filter(user=user).values_list("account_id", flat=True))
    used_by = []
    for kind, user_resource in use.users:
        if user.is_superuser or user_resource.user_profile.account_id in own_account_ids:  # type: ignore[attr-defined]
            used_by.append(f"{kind} {user_resource.name}")
    return SharedResourceInUse(
        kind=use.kind,
        name=(resource.name or "") if readable else "",
        used_by=sorted(used_by),
        other_uses=len(use.users) - len(used_by),
        stops=use.stops,
    )


def changed_fields(values: NewAccount, current: NewAccount) -> set[str]:
    """
    Return the fields of an account that a request changes.

    :param values: The request's values.
    :param current: The account's, as the page shows them.
    :returns: The fields' names.
    """
    changed = set()
    for name in NewAccount.model_fields:
        if getattr(values, name) != getattr(current, name):
            changed.add(name)
    return changed


def check_move(account: Account, parent: Optional[Account]) -> None:
    """
    Check that an account may be put under another.

    :param account: The account.
    :param parent: Its new parent, or None for directly under the Smarter account.
    :raises NewAccountRefusedError: If the parent is the account or under it, or an account under this one shares with
        an account that would no longer be above it.
    """
    new_ancestors: list[int] = []
    if parent is not None:
        new_ancestors = ancestor_ids(parent.pk)
    if account.pk in new_ancestors:
        raise NewAccountRefusedError(_("An account can't be under itself, or under an account that is under it."))
    old_ancestors = set(ancestor_ids(account.pk))
    root = Account.objects.filter(account_number=SMARTER_ACCOUNT_NUMBER).values_list("pk", flat=True)
    left_behind = old_ancestors - set(new_ancestors) - {account.pk} - set(root)
    stranded = Account.objects.filter(pk__in=descendant_ids(account.pk), share_scope_id__in=left_behind).first()
    if stranded is not None:
        message = _(
            "The account %(name)s, which is under this one, shares its resources with an account that would no longer be above it. Change that first."
        )
        raise NewAccountRefusedError(message % {"name": stranded.company_name})


def check_company_name(company_name: str, account: Account) -> None:
    """
    Check an account's new company name.

    :param company_name: The company name.
    :param account: The account.
    :raises NewAccountRefusedError: If it is empty, too long, or another account's.
    """
    if not company_name:
        raise NewAccountRefusedError(_("Enter a company name."))
    if len(company_name) > MAX_COMPANY_NAME_LENGTH:
        raise NewAccountRefusedError(_("The company name is too long."))
    try:
        check_company_name_is_free(company_name, account)
    except AccountConflictError as e:
        raise NewAccountRefusedError(_("Another account has this company name.")) from e


def change_details(account: Account, values: NewAccount, changed: set[str]) -> None:
    """
    Check an account's changed details, and set them.

    :param account: The account, which isn't saved.
    :param values: The request's values.
    :param changed: The names of those that changed.
    :raises NewAccountRefusedError: If one is too long, or a code that doesn't exist.
    """
    details = {}
    for name in ACCOUNT_DETAIL_FIELDS:
        if name in changed:
            # an empty one is None, as in a new account.
            details[name] = getattr(values, name) or None
    try:
        check_account_details(AccountDetails(**details))
    except AccountDetailError as e:
        raise NewAccountRefusedError(detail_error_message(e)) from e
    for name, value in details.items():
        setattr(account, name, value)


def change_hierarchy(account: Account, values: NewAccount, changed: set[str], user: User) -> None:
    """
    Check an account's new parent and sharing, and set them.

    :param account: The account, which isn't saved.
    :param values: The request's values.
    :param changed: The names of those that changed.
    :param user: The user.
    :raises NewAccountRefusedError: If the account can't have that parent, or share with that account.
    """
    if "parent" in changed:
        parent = find_parent(values, user)
        check_move(account, parent)
        account.parent = parent
    if values.share_scope == SHARE_UNCHANGED:
        return
    if "parent" not in changed and "share_scope" not in changed:
        return
    check_share_scope(values, account.parent, user)
    if not values.share_scope:
        account.share_scope = None
    elif values.share_scope == SHARE_WITH_SELF:
        account.share_scope = account
    else:
        account.share_scope = Account.objects.get(account_number=values.share_scope)


def save_account(account: Account, values: NewAccount, user: User) -> None:
    """
    Save the changes to an account.

    :param account: The account.
    :param values: Its new values.
    :param user: The user, who may open the account.
    :raises NewAccountRefusedError: If the user may not change one of them, or it is invalid.
    """
    current = account_detail(account, user).account
    changed = changed_fields(values, current)
    if not changed:
        return
    if changed & locked_fields(account, user):
        raise NewAccountRefusedError(_("You can't change some of these values."))
    if "company_name" in changed:
        check_company_name(values.company_name, account)
        account.company_name = values.company_name
    if "is_active" in changed:
        account.is_active = values.is_active
    if "use_shared_resources" in changed:
        account.use_shared_resources = values.use_shared_resources
    change_details(account, values, changed)
    change_hierarchy(account, values, changed, user)
    try:
        with transaction.atomic():
            account.save()
    except IntegrityError as e:
        logger.warning("user %s could not change account %s: %s", user.pk, account.pk, type(e).__name__)
        raise NewAccountRefusedError(_("The account could not be saved.")) from e
    logger.info("user %s changed account %s: %s", user.pk, account.pk, ", ".join(sorted(changed)))


def not_found_response() -> http.JsonResponse:
    """
    The response for an account that the user may not open.

    :returns: A 404 that doesn't say whether the account exists.
    """
    message = _("This account doesn't exist, or you don't administer it.")
    return errors_response(message, status=HTTPStatus.NOT_FOUND)


class AccountEditorView(SmarterAuthenticatedNeverCachedWebView):
    """
    An account to show on the Account page (``GET``), and saving it (``POST``).

    Both answer 403 to a user who is neither staff nor a superuser, and 404 for an account that they may not open.
    """

    http_method_names = ["get", "post"]

    def get(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return an account.

        :param request: The request, whose ``account`` is its number, or empty for the user's own.
        :returns: An :class:`~smarter.apps.core.account.api.web.contract.AccountDetail`, as JSON.
        """
        user = get_resolved_user(request.user)
        if not isinstance(user, User) or not may_add_users(user):
            return errors_response(_("Only staff can change accounts."), status=HTTPStatus.FORBIDDEN)
        account = current_account(user, request.GET.get("account", "").strip())
        if account is None:
            return not_found_response()
        return http.JsonResponse(account_detail(account, user).to_json(), status=HTTPStatus.OK)

    def post(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Save the account in the body, a :class:`~smarter.apps.core.account.api.web.contract.NewAccount`.

        :param request: The request.
        :returns: The account as it is now, or 400 with why it can't be saved.
        """
        user = get_resolved_user(request.user)
        if not isinstance(user, User) or not may_add_users(user):
            return errors_response(_("Only staff can change accounts."), status=HTTPStatus.FORBIDDEN)
        try:
            values = NewAccount.model_validate(json.loads(request.body or b"{}")).stripped()
        except (ValueError, ValidationError) as e:
            logger.warning("invalid body from user %s: %s", user.pk, type(e).__name__)
            return errors_response(_("Invalid request."))
        account = accounts_to_open(user).filter(account_number=values.account_number).first()
        if account is None:
            return not_found_response()
        try:
            save_account(account, values, user)
        except NewAccountRefusedError as e:
            return errors_response(str(e))
        account = Account.objects.get(pk=account.pk)
        return http.JsonResponse(account_detail(account, user).to_json(), status=HTTPStatus.OK)


class SharedInUseView(SmarterAuthenticatedNeverCachedWebView):
    """
    What turning an account's ``useSharedResources`` off would unshare, which the Account page shows before it is saved.

    It answers 403 to a user who is neither staff nor a superuser, and 404 for an account whose setting they may not
    change.
    """

    http_method_names = ["get"]

    def get(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return the shared resources that an account, and those under it, use.

        :param request: The request, whose ``account`` is the account's number.
        :returns: A :class:`~smarter.apps.core.account.api.web.contract.SharedResourcesInUse`, as JSON.
        """
        user = get_resolved_user(request.user)
        if not isinstance(user, User) or not may_add_users(user):
            return errors_response(_("Only staff can change accounts."), status=HTTPStatus.FORBIDDEN)
        account_number = request.GET.get("account", "").strip()
        account = accounts_to_open(user).filter(account_number=account_number).first()
        if account is None or "use_shared_resources" in locked_fields(account, user):
            return not_found_response()
        resources = [resource_in_use(use, user) for use in shared_in_use(account)]
        response = SharedResourcesInUse(resources=resources)
        return http.JsonResponse(response.to_json(), status=HTTPStatus.OK)


__all__ = ["SHARE_UNCHANGED", "AccountEditorView", "SharedInUseView"]
