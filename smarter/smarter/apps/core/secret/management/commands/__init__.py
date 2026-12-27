"""
The ``manage.py`` commands with which an operator manages credentials on the server.

Users store credentials with manifests. These commands are for the cases in which that isn't possible or isn't enough:
before the first user exists, and while an operator is looking for the cause of a problem.

- :mod:`~smarter.apps.core.secret.management.commands.initialize_bootstrap_secrets` creates the credentials that a new
  platform needs, from a folder of files. Every deployment runs it.
- :mod:`~smarter.apps.core.secret.management.commands.get_secret` prints the decrypted value of a Secret.
- :mod:`~smarter.apps.core.secret.management.commands.update_secret` replaces the value of a Secret.

Whoever can run them can read every credential on the platform, so access to the server must be restricted
accordingly.
"""
