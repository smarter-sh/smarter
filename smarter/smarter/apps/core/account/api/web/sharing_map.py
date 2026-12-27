"""
The sharing diagram of the Account pages: which accounts share resources with the settings in the form, saved or not.

Whether one account can use another's resources depends on the settings of both, and on where each is in the account
tree. The Account and Add New Account pages therefore draw a diagram of the result, and request it again whenever the
user changes the form. Nothing is saved.

**How it works**

For example, a user is about to put an account under another one. The page sends ``GET /api/web/account/sharing-map/``
with these parameters:

- ``account``: the account's number, or empty for a new account.
- ``parent``, ``shareScope`` and ``useSharedResources``: the form's settings. One that is missing has its saved value.

:func:`node_of_account`, or :func:`node_of_new_account`, turns the settings into a node, which replaces the account's
own in an :class:`~smarter.apps.core.account.hierarchy.tree.AccountTree` in memory. :class:`SharingMapBuilder` then
sorts the other accounts of the tree into those whose resources this account could use, and those that could use its
resources.

**Rules**

- Only a staff user or a superuser may call the endpoint.
- The settings are validated as they are when they are saved (:mod:`smarter.apps.core.account.api.web.account_editor`
  and :mod:`smarter.apps.core.account.api.web.new_accounts`). A user who couldn't save a change can't see its effect
  either.
- An account that the user may not open isn't named. The response says only that there are more.

This endpoint is part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from http import HTTPStatus
from typing import Optional

from django import http
from django.utils.translation import gettext as _

from smarter.apps.core.account.hierarchy.tree import AccountNode, AccountTree
from smarter.apps.core.account.membership.new_accounts import SHARE_WITH_SELF
from smarter.apps.core.account.models import Account, User, get_resolved_user
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView

from .account_editor import (
    account_detail,
    change_hierarchy,
    changed_fields,
    locked_fields,
    not_found_response,
)
from .administered_accounts import (
    accounts_to_open,
    may_add_users,
)
from .contract import (
    NewAccount,
    SharingAccount,
    SharingGroup,
    SharingMap,
    SharingSide,
)
from .new_accounts import (
    NewAccountRefusedError,
    check_share_scope,
    find_parent,
)
from .views import errors_response

NEW_ACCOUNT_ID = 0
"""The id, in the tree, of an account that doesn't exist yet.

The ids in the database start at 1.
"""

MAX_SHARING_ACCOUNTS = 5
"""The largest number of accounts that a group of the diagram names.

The others are only counted.
"""


def form_values(params: http.QueryDict, saved: NewAccount) -> NewAccount:
    """
    Return an account's values, with those of the request's sharing settings.

    :param params: The query parameters. A setting that is missing keeps its saved value.
    :param saved: The account's saved values.
    :returns: The values.
    """
    changes: dict[str, str | bool] = {
        "parent": params.get("parent", saved.parent).strip(),
        "share_scope": params.get("shareScope", saved.share_scope).strip(),
    }
    if "useSharedResources" in params:
        changes["use_shared_resources"] = params["useSharedResources"] != "false"
    return saved.model_copy(update=changes)


def blank_account() -> NewAccount:
    """
    Return the values of a new account, before the user enters any.

    :returns: The values: every text is empty, and every yes or no setting is on.
    """
    values: dict[str, str | bool] = {}
    for name, field in NewAccount.model_fields.items():
        values[name] = True if field.annotation is bool else ""
    return NewAccount.model_validate(values)


def node_of_new_account(params: http.QueryDict, user: User) -> AccountNode:
    """
    Return the tree node of an account that doesn't exist yet, with the form's settings.

    :param params: The query parameters.
    :param user: The user.
    :returns: The node, whose id is :data:`NEW_ACCOUNT_ID`.
    :raises NewAccountRefusedError: If the user couldn't create an account with these settings.
    """
    values = form_values(params, blank_account())
    parent = find_parent(values, user)
    check_share_scope(values, parent, user)
    share_scope_id: Optional[int] = None
    if values.share_scope == SHARE_WITH_SELF:
        share_scope_id = NEW_ACCOUNT_ID
    elif values.share_scope:
        share_scope_id = Account.objects.get(account_number=values.share_scope).pk
    return AccountNode(
        pk=NEW_ACCOUNT_ID,
        parent_id=parent.pk if parent else None,
        share_scope_id=share_scope_id,
        uses_shared=values.use_shared_resources,
    )


def node_of_account(account: Account, params: http.QueryDict, user: User) -> AccountNode:
    """
    Return the tree node of an existing account, with the form's settings.

    :param account: The account. The object is changed but not saved.
    :param params: The query parameters.
    :param user: The user, who may open the account.
    :returns: The node.
    :raises NewAccountRefusedError: If the user couldn't save these settings.
    """
    saved = account_detail(account, user).account
    values = form_values(params, saved)
    changed = changed_fields(values, saved)
    if changed & locked_fields(account, user):
        raise NewAccountRefusedError(_("You can't change some of these values."))
    change_hierarchy(account, values, changed, user)
    return AccountNode(
        pk=account.pk,
        parent_id=account.parent_id,  # type: ignore[attr-defined]
        share_scope_id=account.share_scope_id,  # type: ignore[attr-defined]
        uses_shared=values.use_shared_resources,
        name=account.company_name or "",
        number=str(account.account_number),
    )


class SharingMapBuilder:
    """
    Sort the accounts of the tree by whether they share resources with one of them, as the sharing diagram shows it.

    :class:`SharingMapView` creates one for each request, and calls :meth:`side` twice: once for the accounts whose
    resources this account uses, and once for those that use its resources. Each side has three groups: the accounts
    with which resources are shared, those where an account refuses shared resources that are offered to it, and the
    others of the same organization.

    The names of accounts are for the signed-in user. An account that they may not open is left out, and only
    :attr:`~smarter.apps.core.account.api.web.contract.SharingGroup.has_hidden` says that there is one. The Smarter
    account is always named.

    :param tree: The account tree, in which the account has the form's settings.
    :param account_id: The account's id in the tree.
    :param user: The signed-in user.
    """

    def __init__(self, tree: AccountTree, account_id: int, user: User):
        self.tree = tree
        self.account_id = account_id
        self.visible = set(accounts_to_open(user).values_list("pk", flat=True))
        if tree.root_id is not None:
            self.visible.add(tree.root_id)

    def name(self, account_id: Optional[int]) -> str:
        """
        Return an account's name, if the user may know it.

        :param account_id: The account's id, or None.
        :returns: The name. Empty if ``account_id`` is None, the user may not open the account, or it is a new one.
        """
        if account_id is None or account_id not in self.visible:
            return ""
        return self.tree.nodes[account_id].name

    def sort_key(self, account_id: int) -> tuple[bool, int, str]:
        """
        Return an account's sort key in a group: the Smarter account first, then by depth in the tree and by name.

        :param account_id: The account's id.
        :returns: The key.
        """
        depth = len(self.tree.ancestors(account_id))
        return account_id != self.tree.root_id, depth, self.name(account_id).lower()

    def group(self, account_ids: list[int], uses: bool) -> SharingGroup:
        """
        Return one group of accounts, without the names that the user may not know.

        :param account_ids: The ids of the group's accounts.
        :param uses: True if this account uses their resources, and False if they use its resources.
        :returns: The first :data:`MAX_SHARING_ACCOUNTS` of them, the number of the others, and whether there are some
            that the user may not open.
        """
        visible_ids = [account_id for account_id in account_ids if account_id in self.visible]
        visible_ids.sort(key=self.sort_key)
        accounts = []
        for account_id in visible_ids[:MAX_SHARING_ACCOUNTS]:
            node = self.tree.nodes[account_id]
            reader_id = self.account_id if uses else account_id
            account = SharingAccount(
                account_number=node.number,
                name=node.name,
                is_platform=account_id == self.tree.root_id,
                is_above=account_id in self.tree.ancestors(self.account_id),
                refused_by=self.name(self.tree.boundary(reader_id)),
            )
            accounts.append(account)
        return SharingGroup(
            accounts=accounts,
            more=len(visible_ids) - len(accounts),
            has_hidden=len(visible_ids) < len(account_ids),
        )

    def side(self, uses: bool) -> SharingSide:
        """
        Return one side of the diagram.

        :param uses: True for the accounts whose resources this account uses, and False for those that use its
            resources.
        :returns: The accounts between which and this one resources are shared; those where they are offered but
            refused, because an account has turned ``useSharedResources`` off; and the others of its organization,
            where nothing is shared. The last group contains only accounts that the user may open, and doesn't say
            whether there are others.
        """
        shared = []
        refused = []
        unshared = []
        organization = set(self.tree.organization(self.account_id))
        for other_id in self.tree.nodes:
            if other_id == self.account_id:
                continue
            reader_id, owner_id = (self.account_id, other_id) if uses else (other_id, self.account_id)
            if self.tree.may_use(reader_id, owner_id):
                shared.append(other_id)
            elif self.tree.is_offered(reader_id, owner_id):
                refused.append(other_id)
            elif other_id in organization and other_id in self.visible:
                unshared.append(other_id)
        return SharingSide(
            shared=self.group(shared, uses),
            refused=self.group(refused, uses),
            unshared=self.group(unshared, uses),
        )


class SharingMapView(SmarterAuthenticatedNeverCachedWebView):
    """
    Show the effect of an account's sharing settings, before they are saved.

    Route: ``GET /api/web/account/sharing-map/``. The Account and Add New Account pages call it when they open, and
    again whenever the form's settings change, which are the query parameters: see the module's docstring. Nothing is
    saved.

    It needs a staff user or a superuser, and answers ``403`` to anyone else. An account that the user may not open is
    ``404``. Settings that the user couldn't save are ``400``, with the reason.
    """

    http_method_names = ["get"]

    def get(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return whose resources an account could use, and which accounts could use its resources.

        :param request: The request, whose query parameters are ``account``, ``parent``, ``shareScope`` and
            ``useSharedResources``.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A :class:`~smarter.apps.core.account.api.web.contract.SharingMap`, as JSON; or ``400``, ``403`` or
            ``404``.
        """
        user = get_resolved_user(request.user)
        if not isinstance(user, User) or not may_add_users(user):
            return errors_response(_("Only staff can change accounts."), status=HTTPStatus.FORBIDDEN)
        account_number = request.GET.get("account", "").strip()
        account = None
        if account_number:
            account = accounts_to_open(user).filter(account_number=account_number).first()
            if account is None:
                return not_found_response()
        try:
            if account is None:
                node = node_of_new_account(request.GET, user)
            else:
                node = node_of_account(account, request.GET, user)
        except NewAccountRefusedError as e:
            return errors_response(str(e))
        tree = AccountTree.from_database()
        tree.replace(node)
        builder = SharingMapBuilder(tree, node.pk, user)
        response = SharingMap(uses=builder.side(uses=True), used_by=builder.side(uses=False))
        return http.JsonResponse(response.to_json(), status=HTTPStatus.OK)


__all__ = ["MAX_SHARING_ACCOUNTS", "SharingMapView"]
