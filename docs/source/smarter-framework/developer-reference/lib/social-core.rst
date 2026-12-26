Smarter Social Core Library
==============================

``smarter.lib.social_core`` holds Smarter's additions to
`python-social-auth <https://python-social-auth.readthedocs.io/>`__, the package that signs users in to the web console with
an account that they have elsewhere. It adapts the package's LinkedIn backends to LinkedIn's current api. The OpenID Connect
backend is the one to use, because LinkedIn has deprecated the OAuth2 sign-in that the other backends implement.

.. toctree::
   :maxdepth: 1
   :caption: Technical References

   social-core/linkedin
