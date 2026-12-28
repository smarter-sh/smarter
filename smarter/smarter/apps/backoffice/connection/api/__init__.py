"""
The Connection app's part of Smarter's two apis.

- :mod:`~smarter.apps.backoffice.connection.api.web` is its part of the web console's api, which the Connection list
  calls.
- :mod:`~smarter.apps.backoffice.connection.api.v1` is its part of the REST api, which has no endpoints. Clients of the
  REST api manage connections with the cli api, ``/api/v1/cli/``.
"""
