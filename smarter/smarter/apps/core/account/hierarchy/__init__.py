"""
The account hierarchy: how accounts form a tree, and which resources they share within it (ADR-036).

An organization is usually several accounts: a company, its departments and its teams. Every account except the root,
the Smarter account, has a parent. An account can share its resources with a whole branch of the tree, so that, for
example, an IT department defines a database connection once and every other department uses it.

- :mod:`~smarter.apps.core.account.hierarchy.sharing` answers the questions that the platform asks on every request:
  which accounts' resources an account may read, and which resource a name refers to.
- :mod:`~smarter.apps.core.account.hierarchy.tree` holds a copy of the tree in memory, which predicts the effect of a
  change before anyone saves it.
- :mod:`~smarter.apps.core.account.hierarchy.shared_in_use` lists the shared resources that an account would lose, and
  what uses them, if its ``use_shared_resources`` were turned off.
"""
