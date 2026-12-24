"""
The account hierarchy: every account but the root has a parent, and an account reads the resources.

that its ancestors share.

- :mod:`~smarter.apps.core.account.hierarchy.sharing`: an account's ancestors and descendants, the accounts
  whose shared resources it reads, and finding a resource by name among them.
- :mod:`~smarter.apps.core.account.hierarchy.tree`: the account tree in memory, to find out what a change to
  it would do before it is saved.
- :mod:`~smarter.apps.core.account.hierarchy.shared_in_use`: what stops being shared with an account when its
  ``use_shared_resources`` is turned off, and what uses it today.
"""
