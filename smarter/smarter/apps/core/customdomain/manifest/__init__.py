"""
The CustomDomain manifest: how an organization describes its domain in YAML, and what Smarter does with it.

A manifest is a file that a user can review, keep in a Git repository, and apply with ``smarter apply``. This is the
only way to add a custom domain, apart from the Django admin. The package has two halves:

- :mod:`~smarter.apps.core.customdomain.manifest.models` defines what a manifest may contain.
- :mod:`~smarter.apps.core.customdomain.manifest.brokers` carries out the commands on it.
"""
