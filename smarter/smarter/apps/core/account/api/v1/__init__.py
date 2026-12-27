"""
Version 1 of the account REST API, with which a program manages accounts and users: ``/api/v1/accounts/``.

An organization whose personnel or student records are in another system can write a script that creates the same
people in Smarter. Superusers manage accounts and users with this API. Every other user can read their own token usage,
and export their own data.

- :mod:`~smarter.apps.core.account.api.v1.urls` lists the endpoints, and who may call each. Start there.
- :mod:`~smarter.apps.core.account.api.v1.views` contains the views.
- :mod:`~smarter.apps.core.account.api.v1.const` contains the URL namespace.
"""
