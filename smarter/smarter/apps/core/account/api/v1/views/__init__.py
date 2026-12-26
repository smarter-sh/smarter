"""
The views of the account REST API, with one module for each kind of object that a program can manage.

**For superusers**

- :mod:`~smarter.apps.core.account.api.v1.views.account`: accounts.
- :mod:`~smarter.apps.core.account.api.v1.views.user`: users. A new one joins the caller's own account.
- :mod:`~smarter.apps.core.account.api.v1.views.batch_create_users`: many new users of an account, in one request.
- :mod:`~smarter.apps.core.account.api.v1.views.user_profile`: the memberships of users in accounts.
- :mod:`~smarter.apps.core.account.api.v1.views.account_contact`: the people to whom an account's emails are sent.

**For every authenticated user, about themselves**

- :mod:`~smarter.apps.core.account.api.v1.views.usage`: the tokens that they used.
- :mod:`~smarter.apps.core.account.api.v1.views.data_export`: an export of everything that they own.

:mod:`~smarter.apps.core.account.api.v1.views.base` contains the base classes of the views for superusers.
:mod:`~smarter.apps.core.account.api.v1.views.api_key` is a placeholder without any code.
:mod:`smarter.apps.core.account.api.v1.urls` maps the URLs to the views.
"""
