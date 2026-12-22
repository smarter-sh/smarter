"""
The accounts that the Add New User and Add New Account pages suggest as the user types, under the console's account api.

``GET /api/web/account/administered-accounts/?q=<text>`` answers with the accounts whose company name contains the
text, or whose account number starts with it. ``asParent=true`` leaves out the Smarter account, which every account is
under anyway. ``toOpen=true`` is for the Account page's search: it adds the accounts under those that a staff user
belongs to, which they may open there, but not add users to.

An account's name may be confidential, e.g. a customer's, so the pages never receive a list of every account. The api
suggests only the accounts that the user administers on those pages, at most :data:`MAX_ACCOUNT_CHOICES` at once:
every account for a superuser, and the ones that they belong to for a staff user. Any other user gets a 403. The
accounts above a suggestion are named by the same rule, so a department's staff don't learn who else is above them.

This endpoint is part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from http import HTTPStatus
from typing import Optional

from django import http
from django.db.models import Q, QuerySet
from django.utils.translation import gettext as _

from smarter.apps.core.account.api.web.contract import (
    AdministeredAccount,
    AdministeredAccounts,
    NewUserAccount,
)
from smarter.apps.core.account.api.web.reports.contract import (
    MAX_ACCOUNT_CHOICES,
    MAX_FILTER_LENGTH,
)
from smarter.apps.core.account.api.web.views import errors_response
from smarter.apps.core.account.models import (
    Account,
    User,
    UserProfile,
    get_resolved_user,
)
from smarter.apps.core.account.utils.hierarchy import descendant_ids
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.lib.django.views import SmarterAuthenticatedNeverCachedWebView


def may_add_users(user: object) -> bool:
    """
    Whether a user may add users and accounts: an active staff user or superuser.

    :param user: The request's user.
    :returns: True if they may.
    """
    if not isinstance(user, User):
        return False
    if not user.is_active:
        return False
    return user.is_staff or user.is_superuser


def accounts_to_add_to(user: User) -> QuerySet[Account]:
    """
    The accounts that a user may add users to, and put new accounts under.

    :param user: A user who may add users (:func:`may_add_users`).
    :returns: Every account, for a superuser, or else the ones that they belong to, by name.
    """
    accounts = Account.objects.exclude(account_number__isnull=True).order_by("company_name", "account_number")
    if user.is_superuser:
        return accounts
    own_account_ids = UserProfile.objects.filter(user=user).values("account_id")
    return accounts.filter(pk__in=own_account_ids)


def accounts_below(user: User) -> set[int]:
    """
    The accounts that are under one that a staff user belongs to, at any depth.

    They are the ones that the staff user may change. Their own account isn't, unless they belong to one above it too.
    Belonging to the Smarter account counts for nothing here: every account is under it, and changing any account is for
    superusers.

    :param user: The staff user.
    :returns: The accounts' ids.
    """
    own = UserProfile.objects.filter(user=user).exclude(account__account_number=SMARTER_ACCOUNT_NUMBER)
    below: set[int] = set()
    for account_id in own.values_list("account_id", flat=True).distinct():
        below.update(descendant_ids(account_id))
    return below


def accounts_to_open(user: User) -> QuerySet[Account]:
    """
    The accounts that a user may open on the Account page, to change or only to see.

    :param user: A user who may add users (:func:`may_add_users`).
    :returns: Every account, for a superuser, or else the ones that they belong to and those under them, by name.
    """
    if user.is_superuser:
        return accounts_to_add_to(user)
    own_account_ids = UserProfile.objects.filter(user=user).values_list("account_id", flat=True)
    account_ids = accounts_below(user).union(own_account_ids)
    accounts = Account.objects.exclude(account_number__isnull=True).order_by("company_name", "account_number")
    return accounts.filter(pk__in=account_ids)


def account_choice(account: Account) -> NewUserAccount:
    """
    An account, as the pages show it.

    :param account: The account.
    :returns: Its number and name.
    """
    return NewUserAccount(account_number=str(account.account_number), name=account.company_name or "")


def named_ancestors(account: Account, parent_ids: dict[int, Optional[int]], user: User) -> list[NewUserAccount]:
    """
    The accounts above an account that a user may know of.

    :param account: The account.
    :param parent_ids: The id of each account's parent, by the account's id.
    :param user: The user.
    :returns: Those that they administer, nearest first, without the Smarter account.
    """
    ancestor_ids: list[int] = []
    ancestor_id = parent_ids.get(account.pk)
    # an account that was met already is a cycle, which only a direct database edit could create.
    while ancestor_id is not None and ancestor_id != account.pk and ancestor_id not in ancestor_ids:
        ancestor_ids.append(ancestor_id)
        ancestor_id = parent_ids.get(ancestor_id)
    if not ancestor_ids:
        return []
    visible = accounts_to_add_to(user).exclude(account_number=SMARTER_ACCOUNT_NUMBER).in_bulk(ancestor_ids)
    ancestors = []
    for ancestor_id in ancestor_ids:
        if ancestor_id in visible:
            ancestors.append(account_choice(visible[ancestor_id]))
    return ancestors


def suggest_accounts(user: User, text: str, as_parent: bool, to_open: bool = False) -> AdministeredAccounts:
    """
    The accounts that the pages suggest for some text.

    :param user: The user, who may add users.
    :param text: What they typed: part of a company name, or the start of an account number.
    :param as_parent: Whether to leave out the Smarter account.
    :param to_open: Whether they are for the Account page to open, which staff may do with those under theirs too.
    :returns: The accounts that they administer that match it, by name, at most :data:`MAX_ACCOUNT_CHOICES`.
    """
    accounts = accounts_to_open(user) if to_open else accounts_to_add_to(user)
    if as_parent:
        accounts = accounts.exclude(account_number=SMARTER_ACCOUNT_NUMBER)
    if text:
        accounts = accounts.filter(Q(company_name__icontains=text) | Q(account_number__startswith=text))
    parent_ids: dict[int, Optional[int]] = dict(Account.objects.values_list("pk", "parent_id"))
    suggestions = []
    for account in accounts[:MAX_ACCOUNT_CHOICES]:
        choice = account_choice(account)
        suggestion = AdministeredAccount(
            account_number=choice.account_number,
            name=choice.name,
            ancestors=named_ancestors(account, parent_ids, user),
        )
        suggestions.append(suggestion)
    return AdministeredAccounts(accounts=suggestions)


class AdministeredAccountsView(SmarterAuthenticatedNeverCachedWebView):
    """The accounts that the Add New User and Add New Account pages suggest as the user types."""

    http_method_names = ["get"]

    def get(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return the accounts that match the text that the user typed.

        :param request: The request, whose ``q`` is the text.
        :returns: An :class:`~smarter.apps.core.account.api.web.contract.AdministeredAccounts`, as JSON, or 403 for a
            user who is neither staff nor a superuser.
        """
        user = get_resolved_user(request.user)
        if not isinstance(user, User) or not may_add_users(user):
            return errors_response(_("Only staff can add users."), status=HTTPStatus.FORBIDDEN)
        text = request.GET.get("q", "").strip()
        as_parent = request.GET.get("asParent") == "true"
        to_open = request.GET.get("toOpen") == "true"
        suggestions = suggest_accounts(user, text[:MAX_FILTER_LENGTH], as_parent, to_open)
        return http.JsonResponse(suggestions.to_json(), status=HTTPStatus.OK)


__all__ = [
    "AdministeredAccountsView",
    "account_choice",
    "accounts_below",
    "accounts_to_add_to",
    "accounts_to_open",
    "may_add_users",
]
