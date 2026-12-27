"""
The ``manage.py`` commands of the customdomain app, for a domain whose registration or verification needs help.

An organization registers its own domain with ``smarter deploy``, and Celery does the work. An operator uses these
commands when that didn't succeed. Both can do the work in the foreground, where its errors are visible.

- :mod:`~smarter.apps.core.customdomain.management.commands.register_custom_domain` creates the domain's DNS zone, and
  prints the name servers that the organization needs.
- :mod:`~smarter.apps.core.customdomain.management.commands.verify_custom_domain` starts the checks of a domain again,
  for example after they failed because the NS records were late.
"""
