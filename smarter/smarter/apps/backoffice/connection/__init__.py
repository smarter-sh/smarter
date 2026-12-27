"""
The Connection app: how Smarter reaches the databases and APIs that belong to an organization.

A connection stores an address, and how to sign in to it, once. Any number of plugins can then use it without their
authors seeing the credentials, which are kept in Smarter Secrets. The app provides two SAM kinds:

- ``SqlConnection``: a SQL database. SqlPlugins use it to query data and to change it.
- ``ApiConnection``: a web API. ApiPlugins and Vectorstores use it.

**The modules**

- :mod:`~smarter.apps.backoffice.connection.models`: the Django models. Start here.
- :mod:`~smarter.apps.backoffice.connection.manifest`: the manifests of the two kinds, and their brokers.
- :mod:`~smarter.apps.backoffice.connection.execution`: runs the queries and sends the requests.
- :mod:`~smarter.apps.backoffice.connection.ssh` and :mod:`~smarter.apps.backoffice.connection.tls`: SSH tunnels to a
  database, and its TLS certificates.
- :mod:`~smarter.apps.backoffice.connection.signals` and :mod:`~smarter.apps.backoffice.connection.receivers`: report
  each attempt, success and failure, and log it.
"""
