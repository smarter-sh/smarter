"""
Which accounts a user may administer in the web console, and the search that suggests them as the user types.

The Account, Users, Add New Account and Add New User pages all start with an account. They can't offer a list of every
account: a platform may have thousands, and an account's name may be confidential, such as a customer's. The pages
therefore send what the user types to ``GET /api/web/account/administered-accounts/``, which returns only accounts
that the user administers.

**What it provides**

- **The rules**, which the other modules of :mod:`smarter.apps.core.account.api.web` apply as well:
  :func:`may_add_users`, whether a user may use these pages at all; :func:`accounts_to_add_to`, the accounts to which
  they may add users and other accounts; :func:`accounts_below`, those whose settings a staff user may change; and
  :func:`accounts_to_open`, those that they may open on the Account page.
- **The search**: :class:`AdministeredAccountsView`, which calls :func:`suggest_accounts`.

**How it works**

For example, ``GET /api/web/account/administered-accounts/?q=bio`` returns at most
:data:`~smarter.apps.core.account.api.web.reports.contract.MAX_ACCOUNT_CHOICES` accounts whose company name contains
"bio", or whose number starts with it. Two parameters adapt the search to the page:

- ``asParent=true`` omits the Smarter account, because every account is under it anyway.
- ``toOpen=true`` is for the Account page. It adds the accounts under those to which a staff user belongs, which they
  may open there but to which they may not add users.

**Rules**

- A superuser administers every account, and a staff user the accounts to which they belong. The response to anyone
  else is ``403``.
- A suggestion names the accounts above it by the same rule, so a department's staff don't learn who else is above
  them.

This endpoint is part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from http import HTTPStatus
from typing import Optional

from django import http
from django.db.models import Q, QuerySet
from django.utils.translation import gettext as _

from smarter.apps.core.account.hierarchy.sharing import descendant_ids
from smarter.apps.core.account.models import (
    Account,
    User,
    UserProfile,
    get_resolved_user,
)
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.common.const import SMARTER_ACCOUNT_NUMBER

from .contract import (
    AdministeredAccount,
    AdministeredAccounts,
    NewUserAccount,
)
from .reports.contract import (
    MAX_ACCOUNT_CHOICES,
    MAX_FILTER_LENGTH,
)
from .views import errors_response


def may_add_users(user: object) -> bool:
    """
    Return whether a user may add users and accounts: whether they are an active staff user or superuser.

    Every view of the account and user pages checks it first.

    :param user: The request's user.
    :returns: True if they may. False for anything that isn't a :class:`~smarter.apps.core.account.models.User`, such
        as an anonymous user.
    """
    if not isinstance(user, User):
        return False
    if not user.is_active:
        return False
    return user.is_staff or user.is_superuser


def accounts_to_add_to(user: User) -> QuerySet[Account]:
    """
    Return the accounts to which a user may add users, and under which they may create accounts.

    :param user: A user who may add users: see :func:`may_add_users`.
    :returns: Every account for a superuser, or the accounts to which the user belongs for a staff user, by company
        name. An account without a number is omitted.
    """
    accounts = Account.objects.exclude(account_number__isnull=True).order_by("company_name", "account_number")
    if user.is_superuser:
        return accounts
    own_account_ids = UserProfile.objects.filter(user=user).values("account_id")
    return accounts.filter(pk__in=own_account_ids)


def accounts_below(user: User) -> set[int]:
    """
    Return the accounts under those to which a staff user belongs, at any depth: the accounts that they may change.

    A user's own account isn't one of them, unless the user also belongs to an account above it. Belonging to the
    Smarter account grants nothing here: every account is under it, and only a superuser may change any account.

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
    Return the accounts that a user may open on the Account page, whether to change them or only to view them.

    :param user: A user who may add users: see :func:`may_add_users`.
    :returns: Every account for a superuser, or the accounts to which the user belongs and those under them for a
        staff user, by company name. An account without a number is omitted.
    """
    if user.is_superuser:
        return accounts_to_add_to(user)
    own_account_ids = UserProfile.objects.filter(user=user).values_list("account_id", flat=True)
    account_ids = accounts_below(user).union(own_account_ids)
    accounts = Account.objects.exclude(account_number__isnull=True).order_by("company_name", "account_number")
    return accounts.filter(pk__in=account_ids)


def account_choice(account: Account) -> NewUserAccount:
    """
    Return an account in the form in which the pages display it.

    :param account: The account.
    :returns: The account's number and company name.
    """
    return NewUserAccount(account_number=str(account.account_number), name=account.company_name or "")


def named_ancestors(account: Account, parent_ids: dict[int, Optional[int]], user: User) -> list[NewUserAccount]:
    """
    Return the accounts above an account whose names a user may see.

    :param account: The account.
    :param parent_ids: The id of each account's parent, by the account's id.
    :param user: The user.
    :returns: The accounts above it that the user administers, nearest first, without the Smarter account.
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
    Return the accounts that a page suggests for what the user has typed.

    :param user: The user, who may add users: see :func:`may_add_users`.
    :param text: Part of a company name, or the start of an account number. Empty matches every account.
    :param as_parent: Whether to omit the Smarter account.
    :param to_open: Whether to include the accounts that the user may open but to which they may not add users: see
        :func:`accounts_to_open`.
    :returns: The matching accounts, by company name, at most
        :data:`~smarter.apps.core.account.api.web.reports.contract.MAX_ACCOUNT_CHOICES`.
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
    """
    Search the accounts that the signed-in user administers.

    Route: ``GET /api/web/account/administered-accounts/``. The Account, Users, Add New Account and Add New User pages
    call it as the user types, and show the results as suggestions. It needs a staff user or a superuser, and answers
    ``403`` to anyone else. The query parameters are ``q``, the text, and ``asParent`` and ``toOpen``, which the
    module's docstring explains.
    """

    http_method_names = ["get"]

    def get(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return the accounts that match what the user has typed.

        :param request: The request, whose query parameters are ``q``, ``asParent`` and ``toOpen``. A ``q`` that is
            longer than a company name can be is truncated.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: An :class:`~smarter.apps.core.account.api.web.contract.AdministeredAccounts`, as JSON; or ``403``
            for a user who is neither staff nor a superuser.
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
