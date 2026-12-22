"""
What an account's sharing settings result in, under the console's account api, ``/api/web/account/sharing-map/``.

The Account and Add New Account pages draw it under the settings, and ask again as the user changes them: ``GET`` takes
the form's ``parent``, ``shareScope`` and ``useSharedResources``, which needn't be saved, and the ``account`` that they
are of, or none for a new one. It answers with whose resources the account could use, and which accounts could use its
own. Nothing is saved.

The settings are checked as they are when they are saved (:mod:`smarter.apps.core.account.api.web.account_editor` and
:mod:`smarter.apps.core.account.api.web.new_accounts`), so nobody learns what a change would do that they couldn't make. An
account that the user may not open isn't named: the answer only says that there are some.

This endpoint is part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from http import HTTPStatus
from typing import Optional

from django import http
from django.utils.translation import gettext as _

from smarter.apps.core.account.api.web.account_editor import (
    account_detail,
    change_hierarchy,
    changed_fields,
    locked_fields,
    not_found_response,
)
from smarter.apps.core.account.api.web.administered_accounts import (
    accounts_to_open,
    may_add_users,
)
from smarter.apps.core.account.api.web.contract import (
    NewAccount,
    SharingAccount,
    SharingGroup,
    SharingMap,
    SharingSide,
)
from smarter.apps.core.account.api.web.new_accounts import (
    NewAccountRefusedError,
    check_share_scope,
    find_parent,
)
from smarter.apps.core.account.api.web.views import errors_response
from smarter.apps.core.account.models import Account, User, get_resolved_user
from smarter.apps.core.account.utils.account_tree import AccountNode, AccountTree
from smarter.apps.core.account.utils.new_accounts import SHARE_WITH_SELF
from smarter.lib.django.views import SmarterAuthenticatedNeverCachedWebView

NEW_ACCOUNT_ID = 0
"""The id, in the tree, of an account that doesn't exist yet.

The database starts at 1.
"""

MAX_SHARING_ACCOUNTS = 5
"""The most accounts that each group of the diagram names."""


def form_values(params: http.QueryDict, saved: NewAccount) -> NewAccount:
    """
    Return an account's values, with the settings that are in the form.

    :param params: The request's parameters. One that is missing is as it is saved.
    :param saved: The account's values, as the page shows them.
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

    :returns: The values. Only those that decide the sharing matter here.
    """
    values: dict[str, str | bool] = {}
    for name, field in NewAccount.model_fields.items():
        values[name] = True if field.annotation is bool else ""
    return NewAccount.model_validate(values)


def node_of_new_account(params: http.QueryDict, user: User) -> AccountNode:
    """
    Return a new account, as the form has it.

    :param params: The request's parameters.
    :param user: The user.
    :returns: The account, with :data:`NEW_ACCOUNT_ID`.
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
    Return an account, as the form has it.

    :param account: The account, which is changed but not saved.
    :param params: The request's parameters.
    :param user: The user, who may open the account.
    :returns: The account.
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
    Sorts the accounts around one by what sharing does between them.

    :param tree: The account tree, with the account as the form has it.
    :param account_id: The account's id in the tree.
    :param user: The user, who learns the names of the accounts that they may open, and the Smarter account's.
    """

    def __init__(self, tree: AccountTree, account_id: int, user: User):
        self.tree = tree
        self.account_id = account_id
        self.visible = set(accounts_to_open(user).values_list("pk", flat=True))
        if tree.root_id is not None:
            self.visible.add(tree.root_id)

    def name(self, account_id: Optional[int]) -> str:
        """
        Return an account's name.

        :param account_id: The account's id, or None.
        :returns: The name, or empty if there is no account, the user may not know it, or it is a new one.
        """
        if account_id is None or account_id not in self.visible:
            return ""
        return self.tree.nodes[account_id].name

    def sort_key(self, account_id: int) -> tuple[bool, int, str]:
        """
        Return what the accounts of a group are sorted by: the Smarter account, then the highest in the tree, by name.

        :param account_id: The account's id.
        :returns: The key.
        """
        depth = len(self.tree.ancestors(account_id))
        return account_id != self.tree.root_id, depth, self.name(account_id).lower()

    def group(self, account_ids: list[int], uses: bool) -> SharingGroup:
        """
        Return some accounts as the diagram shows them.

        :param account_ids: Their ids.
        :param uses: Whether they are ones whose resources this account uses, rather than ones that use its own.
        :returns: The first of them, how many more there are, and whether there are some that the user may not know of.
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

        :param uses: Whether it is whose resources this account uses, rather than who uses its own.
        :returns: The accounts between which and this one resources are shared, those where they are refused, and the
            others in its organization, where they aren't shared. Only those that the user may know of are among the
            last: it says nothing of the rest.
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
    What an account's sharing settings result in, before they are saved.

    It answers 403 to a user who is neither staff nor a superuser, 404 for an account that they may not open, and 400,
    with why, for settings that they couldn't save.
    """

    http_method_names = ["get"]

    def get(self, request, *args, **kwargs) -> http.JsonResponse:
        """
        Return whose resources an account could use, and which accounts could use its own.

        :param request: The request, whose ``account`` is the account's number, or empty for a new one, and whose
            ``parent``, ``shareScope`` and ``useSharedResources`` are the form's.
        :returns: A :class:`~smarter.apps.core.account.api.web.contract.SharingMap`, as JSON.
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
