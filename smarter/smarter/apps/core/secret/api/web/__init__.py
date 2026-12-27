"""
The web console's API for Secrets, with which its Secret list shows, copies, renames and deletes credentials.

A user who manages credentials in the console sees them as a table. The table is a React application that gets its
rows from this API, and calls it for each action on a row.

:mod:`~smarter.apps.core.secret.api.web.urls` mounts the endpoints at ``/api/web/secret/``. Their views are in
:mod:`smarter.apps.core.secret.views.listview.api`. Programs use the REST API, in
:mod:`smarter.apps.core.secret.api.v1.views`, instead.
"""
