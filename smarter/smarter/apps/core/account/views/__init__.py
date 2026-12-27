"""
The pages of the Account app, and the base classes of other apps' views that need to know the user.

**Pages of the web console**, which Django answers with the single-page console (ADR-035):

- :mod:`~smarter.apps.core.account.views.edit_account` and :mod:`~smarter.apps.core.account.views.add_accounts`: the
  Account and Add New Account pages.
- :mod:`~smarter.apps.core.account.views.edit_users` and :mod:`~smarter.apps.core.account.views.add_users`: the Users
  and Add New User pages.
- :mod:`~smarter.apps.core.account.views.budget`: the Budget pages.

These views contain no data. The pages get it from :mod:`smarter.apps.core.account.api.web`, and the Budget list from
an API in its own package.

**Pages that Django renders**

- :mod:`~smarter.apps.core.account.views.unsubscribe`: the page on which someone stops Smarter's emails.
- :mod:`~smarter.apps.core.account.views.email`: previews of the emails, for developers.

**For the views of every app**

- :mod:`~smarter.apps.core.account.views.base`: the base classes of views that need the request's user and account.
- :mod:`~smarter.apps.core.account.views.shortcuts`: how a view finds a resource without revealing a private one.
"""
