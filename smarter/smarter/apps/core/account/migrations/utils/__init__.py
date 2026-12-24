"""Code that migrations run, kept out of the migration files so that several migrations, a management command and tests can share it.

- :mod:`~smarter.apps.core.account.migrations.utils.sharing`: the data step that every app's ``*_sharing`` migration runs.
- :mod:`~smarter.apps.core.account.migrations.utils.user_merge`: merging duplicate users.

Django's migration loader skips packages, so nothing here is taken for a migration.
"""
