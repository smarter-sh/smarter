"""
The HTTP APIs of the Account app: one for programs, and one for the web console.

Both manage accounts and their users, but for different callers, so they are separate:

- :mod:`~smarter.apps.core.account.api.v1` is the REST API, under ``/api/v1/accounts/``. A script calls it, usually with
  an API key. It is public and versioned, because its clients are not updated together with the platform.
- :mod:`~smarter.apps.core.account.api.web` is the web console's API, under ``/api/web/account/``. The console calls it
  with the browser's session. It serves the console's pages, and changes with them.

:mod:`~smarter.apps.core.account.api.token_authentication_helpers` has the base classes of the REST API's authenticated
views. Other apps use them too.
"""
