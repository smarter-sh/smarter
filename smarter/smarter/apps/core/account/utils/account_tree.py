"""
The account tree in memory, to find out what a change to it would do before it is saved.

:func:`~smarter.apps.core.account.utils.hierarchy.readable_account_ids` is the rule that decides whose resources an account
may use, from the database. :class:`AccountTree` applies the same rule to a copy of the tree, in which one account can be
given another parent, or other sharing: :meth:`AccountTree.replace`. Nothing is saved. A test compares the two for every
pair of accounts, so a change to the rule is a change to both.

.. code-block:: python

    from smarter.apps.core.account.utils.account_tree import AccountTree

    tree = AccountTree.from_database()
    tree.replace(dataclasses.replace(tree.nodes[account.pk], uses_shared=False))
    tree.may_use(reader_id=account.pk, owner_id=it_department.pk)
"""

from dataclasses import dataclass
from typing import Optional

from smarter.apps.core.account.models import Account
from smarter.common.const import SMARTER_ACCOUNT_NUMBER


@dataclass(frozen=True)
class AccountNode:
    """
    An account's place in the tree, and its sharing.

    :param pk: The account's id.
    :param parent_id: The id of the account above it, or None for directly under the root.
    :param share_scope_id: The id of the account whose whole subtree may use its resources, or None for nobody.
    :param uses_shared: Its ``use_shared_resources``.
    :param name: Its company name.
    :param number: Its account number.
    """

    pk: int
    parent_id: Optional[int]
    share_scope_id: Optional[int]
    uses_shared: bool
    name: str = ""
    number: str = ""


class AccountTree:
    """
    A copy of the account tree.

    :param nodes: Its accounts.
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
        Return the tree as it is saved, in one query.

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
        Put an account in the tree, in place of the one that has its id, if any.

        :param node: The account.
        """
        self.nodes[node.pk] = node
        self._ancestors.clear()

    def ancestors(self, account_id: int) -> list[int]:
        """
        Return an account and those above it, nearest first, ending with the root.

        :param account_id: The account's id.
        :returns: Their ids.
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
        Return the nearest account, of an account and those above it, whose ``use_shared_resources`` is off.

        :param account_id: The account's id.
        :returns: Its id, or None. It is never the root.
        """
        for ancestor_id in self.ancestors(account_id):
            if ancestor_id != self.root_id and not self.nodes[ancestor_id].uses_shared:
                return ancestor_id
        return None

    def is_offered(self, reader_id: int, owner_id: int) -> bool:
        """
        Whether an account shares its resources with another, which may still refuse them.

        :param reader_id: The id of the account that would use the resources.
        :param owner_id: The id of the account that owns them.
        :returns: True if it does.
        """
        share_scope_id = self.nodes[owner_id].share_scope_id
        return share_scope_id in self.ancestors(reader_id)

    def may_use(self, reader_id: int, owner_id: int) -> bool:
        """
        Whether an account may use another's resources: they are shared with it, and it doesn't refuse them.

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
        Return the accounts of an account's organization: the top-level account above it, and everything under that.

        :param account_id: The account's id.
        :returns: Their ids, without the account's own. The root, which is above every organization, has none.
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
