"""
Extensions of ``social_core``, the package that lets users sign in with an account of another service.

`python-social-auth <https://python-social-auth.readthedocs.io/>`__ provides a backend for each service, e.g. for Google
and GitHub. Its backends for LinkedIn don't support LinkedIn's current api, so
:mod:`smarter.lib.social_core.backends.linkedin` provides replacements. ``AUTHENTICATION_BACKENDS`` in the Django
settings lists the backends that are enabled.
"""
