"""
The Account page's api: read and change an account, and see what stops working if it no longer uses shared resources.

An administrator uses the Account page to keep an account's details correct, and to decide how it takes part in the
account tree: which account it is under, whose resources it uses, and who may use its own.

**What it provides**

- :class:`AccountEditorView`, ``/api/web/account/account-editor/``: ``GET`` returns an account and which of its values
  the user may change, and ``POST`` saves it. The page finds other accounts with
  :mod:`smarter.apps.core.account.api.web.administered_accounts`.
- :class:`SharedInUseView`, ``GET /api/web/account/shared-in-use/``: the shared resources that an account uses, which
  it loses if its ``useSharedResources`` is turned off.

**How it works**

For example, a user corrects an account's phone number:

1. The page sends ``GET account-editor/?account=1234-5678-9012``. :func:`account_detail` returns the account's values,
   and :func:`locked_fields` the names of those that this user may not change, which the page disables.
2. The page posts the whole account, a :class:`~smarter.apps.core.account.api.web.contract.NewAccount`, to
   ``account-editor/``. The account number says which account it is.
3. :func:`save_account` compares it with the saved account, and validates and saves only the values that differ. An
   old value that wouldn't be accepted today, such as the country ``USA``, therefore doesn't prevent another change.

**Who may change what**

Only a staff user or a superuser may call these endpoints.

- A superuser changes any account.
- A staff user changes the accounts under one to which they belong. Their own account is read-only, unless they also
  belong to one above it.

  - In an account to which they belong as well, they change everything except the number, the parent, which decides
    whose resources the account's users can read, and whether it is active.
  - In any other, they change only ``useSharedResources``, which restricts the account. With ``shareScope``, for
    example, they could give themselves access to the account's resources.

- Nobody changes an account's number, or moves the Smarter account, which is the root of the account tree.

An account's ``parent`` and ``shareScope`` follow the rules of :mod:`smarter.apps.core.account.api.web.new_accounts`.
A staff user may not know of every account above their own, so a response never names an account that the user may not
open.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from http import HTTPStatus
from typing import Optional

from django import http
from django.db import IntegrityError, transaction
from django.utils.translation import gettext as _
from pydantic import ValidationError
from pydantic.alias_generators import to_camel

from smarter.apps.core.account.hierarchy.shared_in_use import SharedInUse, shared_in_use
from smarter.apps.core.account.hierarchy.sharing import ancestor_ids, descendant_ids
from smarter.apps.core.account.membership.new_accounts import (
    ACCOUNT_DETAIL_FIELDS,
    SHARE_WITH_SELF,
    AccountConflictError,
    AccountDetailError,
    AccountDetails,
    check_account_details,
    check_company_name_is_free,
)
from smarter.apps.core.account.models import (
    Account,
    User,
    UserProfile,
    get_resolved_user,
)
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .administered_accounts import (
    accounts_below,
    accounts_to_add_to,
    accounts_to_open,
    may_add_users,
)
from .contract import (
    AccountDetail,
    NewAccount,
    SharedResourceInUse,
    SharedResourcesInUse,
)
from .new_accounts import (
    MAX_COMPANY_NAME_LENGTH,
    NewAccountRefusedError,
    check_share_scope,
    detail_error_message,
    find_parent,
)
from .views import errors_response

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

SHARE_UNCHANGED = "unchanged"
"""
The ``shareScope`` that stands for a choice that the user couldn't make themselves.

The page receives it instead of an account that the user doesn't administer, and sends it back to leave the account's
sharing as it is.
"""


def current_account(user: User, account_number: str) -> Optional[Account]:
    """
    Return the account that the page shows.

    :param user: The user, who may add users.
    :param account_number: The number of an account, or empty for the one that the web console acts as.
    :returns: The account. None if it doesn't exist or the user may not open it, which the caller can't tell apart.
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
    :returns: The fields' names, as :class:`~smarter.apps.core.account.api.web.contract.NewAccount` defines them. All
        of them if the account is read-only to the user.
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
    Return whether a user belongs to an account.

    :param user: The user.
    :param account: The account.
    :returns: True if the user has a profile in the account.
    """
    return UserProfile.objects.filter(user=user, account=account).exists()


def note_for(account: Account, user: User) -> str:
    """
    Return the explanation that the page shows to a user who may change little or nothing of an account.

    :param account: The account.
    :param user: The user.
    :returns: The explanation, in the user's language. Empty if the user may change the account.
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
    :returns: The parent's number, and the text to show if the user can't choose that parent. Both are empty for a
        top-level account. If the user belongs to the parent, the text is empty. If not, the number is empty, and the
        text names the parent only if the user may open it.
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
    Return which accounts an account shares its resources with, as the page shows it.

    :param account: The account.
    :param user: The user.
    :returns: The ``shareScope``, and the text that describes it if it is :data:`SHARE_UNCHANGED`. The text is empty
        otherwise.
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
    Return an account, as the page shows it to a user.

    :param account: The account.
    :param user: The user, who may open the account.
    :returns: The account's values, and which of them the user may not change.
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
    Return a shared resource that an account uses, without any name that the user may not know.

    :param use: The shared resource, and the resources that use it.
    :param user: The user. For anyone but a superuser, the resources that use it are named only if they are in one of
        the user's own accounts, because an account's resources are hidden from the accounts above it. The others are
        counted.
    :returns: The shared resource, as the page shows it.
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

    :param values: The values in the request.
    :param current: The account's saved values, as :func:`account_detail` returns them.
    :returns: The names of the fields that differ.
    """
    changed = set()
    for name in NewAccount.model_fields:
        if getattr(values, name) != getattr(current, name):
            changed.add(name)
    return changed


def check_move(account: Account, parent: Optional[Account]) -> None:
    """
    Check that an account can be moved under another one.

    :param account: The account.
    :param parent: Its new parent, or None to move it directly under the Smarter account.
    :raises NewAccountRefusedError: If the new parent is the account itself or an account under it, or if an account
        under this one shares its resources with an account that would no longer be above it.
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
    Validate an account's new company name.

    :param company_name: The company name.
    :param account: The account.
    :raises NewAccountRefusedError: If the name is empty or too long, or another account has it.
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
    Validate the details of an account that changed, such as its address, and set them on the account.

    :param account: The account, which isn't saved.
    :param values: The values in the request.
    :param changed: The names of the fields that changed.
    :raises NewAccountRefusedError: If a value is too long, or a code such as the country doesn't exist.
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
    Validate an account's new parent and sharing, and set them on the account.

    :param account: The account, which isn't saved.
    :param values: The values in the request.
    :param changed: The names of the fields that changed.
    :param user: The user who changes the account.
    :raises NewAccountRefusedError: If the account can't have that parent, or can't share its resources with that
        account.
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

    Nothing is saved if one of them is refused.

    :param account: The account.
    :param values: The values in the request.
    :param user: The user, who may open the account.
    :raises NewAccountRefusedError: If a value is invalid, or the user may not change it.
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
    Return the response for an account that the user may not open.

    :returns: A ``404`` response, which doesn't reveal whether the account exists.
    """
    message = _("This account doesn't exist, or you don't administer it.")
    return errors_response(message, status=HTTPStatus.NOT_FOUND)


class AccountEditorView(SmarterAuthenticatedNeverCachedWebView):
    """
    Read an account for the Account page (``GET``), and save the user's changes to it (``POST``).

    Route: ``/api/web/account/account-editor/``. Both need a staff user or a superuser, and answer ``403`` to anyone
    else. The response is an :class:`~smarter.apps.core.account.api.web.contract.AccountDetail`, which also has the
    names of the fields that the user may not change. ``GET`` returns the account that the web console acts as, unless
    the ``account`` query parameter has another number.

    An account that the user may not open is ``404``, exactly as one that doesn't exist. A change that is refused is
    ``400``, with the reason, and nothing is saved.
    """

    http_method_names = ["get", "post"]

    def get(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return an account, and which of its values the user may change.

        :param request: The request, whose ``account`` query parameter is an account number. Without it, the account
            is the one that the web console acts as.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: An :class:`~smarter.apps.core.account.api.web.contract.AccountDetail`, as JSON; or ``403`` or
            ``404``.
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
        Save an account.

        :param request: The request, whose body is a :class:`~smarter.apps.core.account.api.web.contract.NewAccount`
            with the account's number.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The saved account, an :class:`~smarter.apps.core.account.api.web.contract.AccountDetail`, as JSON;
            ``400``, with the reason, if a change is refused; or ``403`` or ``404``.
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
    List the shared resources that an account would lose if its ``useSharedResources`` were turned off.

    Route: ``GET /api/web/account/shared-in-use/?account=<number>``. The Account page calls it when the user turns the
    setting off, and shows the result as a warning before they save. It includes what the accounts under this one use,
    because the setting applies to them as well. Nothing is changed.

    It needs a staff user or a superuser, and answers ``403`` to anyone else. The answer is ``404`` for an account
    whose ``useSharedResources`` the user may not change.
    """

    http_method_names = ["get"]

    def get(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return the shared resources that an account, and the accounts under it, use.

        :param request: The request, whose ``account`` query parameter is the account's number.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A :class:`~smarter.apps.core.account.api.web.contract.SharedResourcesInUse`, as JSON; or ``403`` or
            ``404``.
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
