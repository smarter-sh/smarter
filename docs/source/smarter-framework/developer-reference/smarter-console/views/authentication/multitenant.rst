Multitenant Sign-in
===================

The authentication backends of a multitenant platform: Google, GitHub and Django's model backend, each of which
asks Account Manager whether the user has an active subscription before it signs them in. A deployment selects them
with ``DJANGO_AUTHENTICATION_BACKENDS``.

.. automodule:: smarter.apps.core.account.auth.multitenant
    :members:
    :undoc-members:
    :show-inheritance:
