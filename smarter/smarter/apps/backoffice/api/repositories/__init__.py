"""
GitHub repositories of Smarter manifests: how the platform clones one, and applies what it holds.

- :mod:`~smarter.apps.backoffice.api.repositories.loader` finds a repository's manifests, orders them by their
  dependencies, and applies them. ``manage.py load_from_github`` is built on it.
- :mod:`~smarter.apps.backoffice.api.repositories.apply` runs the loader for the web console's Apply page, with only
  what a user may do.
- :mod:`~smarter.apps.backoffice.api.repositories.owners` reads ``owners.yaml``, which gives a repository's folders to
  different users.
- :mod:`~smarter.apps.backoffice.api.repositories.scripts` runs the scripts that ``scripts/scripts.yaml`` lists, e.g. to
  create a database.
"""
