"""
The APIs of the secret app: one for programs, and one for the web console.

Both return information about a credential, such as its name and expiration date, and never its value.

- :mod:`~smarter.apps.core.secret.api.v1.views` is the REST API for programs, at ``/api/v1/secrets/``. Only superusers
  may use it. Its responses are part of the API contract, so they don't change without notice.
- :mod:`~smarter.apps.core.secret.api.web` is for the Secret list of the web console, at ``/api/web/secret/``. It
  returns the rows of the list, and copies, renames and deletes a Secret. It may change with the console.

Neither accepts a credential. A user enters one with a Secret manifest.
"""
