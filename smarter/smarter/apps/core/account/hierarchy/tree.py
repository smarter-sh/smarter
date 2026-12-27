"""
The account tree in memory: a model of the tree that predicts the effect of a change before it is saved.

An administrator who is about to move an account, or to change its sharing, needs to know which accounts would gain or
lose access to its resources. The database can only describe the tree as it is. :class:`AccountTree` is a copy, in which
the administrator's unsaved change can be made.

**How it works**

:func:`~smarter.apps.core.account.hierarchy.sharing.readable_account_ids` is the rule that decides, from the database,
whose resources an account may use. :class:`AccountTree` applies the same rule to its copy. For example, this code
finds out whether an account could still use the IT department's resources with ``use_shared_resources`` off:

.. code-block:: python

    from dataclasses import replace

    from smarter.apps.core.account.hierarchy.tree import AccountTree

    tree = AccountTree.from_database()
    tree.replace(replace(tree.nodes[account.pk], uses_shared=False))
    tree.may_use(reader_id=account.pk, owner_id=it_department.pk)

The sharing map of the web console's account editor
(:mod:`smarter.apps.core.account.api.web.sharing_map`) is built this way.

**Rules**

- Nothing is ever saved.
- The rule exists twice, here and in :mod:`~smarter.apps.core.account.hierarchy.sharing`. A test compares the two for
  every pair of accounts, so a change to one must be made to both.
"""

from dataclasses import dataclass
from typing import Optional

from smarter.apps.core.account.models import Account
from smarter.common.const import SMARTER_ACCOUNT_NUMBER


@dataclass(frozen=True)
class AccountNode:
    """
    One organization, department or team in an :class:`AccountTree`: where it stands, and what it shares.

    It holds the few facts about an :class:`~smarter.apps.core.account.models.Account` that decide who may use its
    resources: which account it is under, which accounts it shares with, and whether it accepts what others share. An IT
    department that shares with its whole company, for example, has the company's id as its ``share_scope_id``.

    :meth:`AccountTree.from_database` creates one node for each account. A node is immutable. To model a change to an
    account, create a modified copy with :func:`dataclasses.replace`, and pass the copy to :meth:`AccountTree.replace`.

    :param pk: The account's id.
    :param parent_id: The id of the account above it, or None for an account directly under the root, and for the root.
    :param share_scope_id: The id of the account whose whole subtree may use this account's resources, or None if the
        account shares nothing.
    :param uses_shared: The account's ``use_shared_resources``. False limits it, and every account under it, to the
        resources of its own subtree and of the root.
    :param name: Its company name.
    :param number: Its account number. The tree recognizes the root by it.
    """

    pk: int
    parent_id: Optional[int]
    share_scope_id: Optional[int]
    uses_shared: bool
    name: str = ""
    number: str = ""


class AccountTree:
    """
    A draft of the platform's organization chart, in which a change can be tried before it is made.

    The chart shows which company, department and team is under which, and that decides whose databases, LLMClients and
    other resources each of them may use. Moving a department, or no longer sharing with it, can therefore break the
    work of people who aren't asked. An administrator who considers such a change needs to know who would gain or lose
    access. This class answers that from a copy of the chart, so nothing is saved until they decide.

    Create one with :meth:`from_database`, apply a proposed change with :meth:`replace`, and ask :meth:`may_use`. The
    other methods are the parts of that answer: :meth:`is_offered` is the owner's side, the accounts that it shares
    with, and :meth:`boundary` is the reader's, which may refuse what is shared from outside its subtree.

    Each account's ancestors are computed once, and kept until :meth:`replace` changes the tree.

    :param nodes: The accounts. The one whose number is ``SMARTER_ACCOUNT_NUMBER`` is the root.
    """

    def __init__(self, nodes: list[AccountNode]):
        self.nodes: dict[int, AccountNode] = {}
        self.root_id: Optional[int] = None
        self._ancestors: dict[int, list[int]] = {}
        for node in nodes:
            self.nodes[node.pk] = node
            if node.number == SMARTER_ACCOUNT_NUMBER:
                self.root_id = node.pk

    @classmethod
    def from_database(cls) -> "AccountTree":
        """
        Return the tree as it is saved, read in one query.

        :returns: The tree.
        """
        nodes = []
        for account in Account.objects.all():
            node = AccountNode(
                pk=account.pk,
                parent_id=account.parent_id,  # type: ignore[attr-defined]
                share_scope_id=account.share_scope_id,  # type: ignore[attr-defined]
                uses_shared=account.use_shared_resources,
                name=account.company_name or "",
                number=str(account.account_number or ""),
            )
            nodes.append(node)
        return cls(nodes)

    def replace(self, node: AccountNode) -> None:
        """
        Add an account to the tree, or replace the one that has the same id.

        :param node: The account.
        """
        self.nodes[node.pk] = node
        self._ancestors.clear()

    def ancestors(self, account_id: int) -> list[int]:
        """
        Return an account and its ancestors, nearest first, ending with the root.

        :param account_id: The account's id.
        :returns: Their ids, starting with ``account_id``.
        """
        if account_id in self._ancestors:
            return self._ancestors[account_id]
        retval: list[int] = []
        current_id: Optional[int] = account_id
        # an account that was met already is a cycle, which only a direct database edit could create.
        while current_id is not None and current_id not in retval:
            retval.append(current_id)
            current_id = self.nodes[current_id].parent_id
        if self.root_id is not None and self.root_id not in retval:
            retval.append(self.root_id)
        self._ancestors[account_id] = retval
        return retval

    def boundary(self, account_id: int) -> Optional[int]:
        """
        Return the nearest account whose ``use_shared_resources`` is off, among an account and its ancestors.

        :param account_id: The account's id.
        :returns: That account's id, or None if shared resources are on all the way up. It is never the root.
        """
        for ancestor_id in self.ancestors(account_id):
            if ancestor_id != self.root_id and not self.nodes[ancestor_id].uses_shared:
                return ancestor_id
        return None

    def is_offered(self, reader_id: int, owner_id: int) -> bool:
        """
        Return whether an account shares its resources with another, which may still refuse them.

        :param reader_id: The id of the account that would use the resources.
        :param owner_id: The id of the account that owns them.
        :returns: True if the owner's ``share_scope`` is the reader or one of the reader's ancestors.
        """
        share_scope_id = self.nodes[owner_id].share_scope_id
        return share_scope_id in self.ancestors(reader_id)

    def may_use(self, reader_id: int, owner_id: int) -> bool:
        """
        Return whether an account may use another's resources: they are shared with it, and it doesn't refuse them.

        :param reader_id: The id of the account that would use the resources.
        :param owner_id: The id of the account that owns them.
        :returns: True if it may. An account may always use its own.
        """
        if reader_id == owner_id:
            return True
        if not self.is_offered(reader_id, owner_id):
            return False
        boundary_id = self.boundary(reader_id)
        if boundary_id is None or owner_id == self.root_id:
            return True
        return boundary_id in self.ancestors(owner_id)

    def organization(self, account_id: int) -> list[int]:
        """
        Return the other accounts of an account's organization: its top-level account, and everything under that.

        :param account_id: The account's id.
        :returns: Their ids, without the account's own. The list is empty for the root, which is above every
            organization.
        """
        if account_id == self.root_id:
            return []
        own = [ancestor_id for ancestor_id in self.ancestors(account_id) if ancestor_id != self.root_id]
        top_id = own[-1]
        retval = []
        for other_id in self.nodes:
            if other_id != account_id and top_id in self.ancestors(other_id):
                retval.append(other_id)
        return retval


__all__ = ["AccountNode", "AccountTree"]
