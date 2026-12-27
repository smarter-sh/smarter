"""
The web console's API for API keys, mounted at ``/api/web/authtoken/``.

A person who signs in to the web console uses it to give API keys to their programs, to see what each key costs, and to
turn off a key that is no longer needed. The package has the endpoints for all three:

- :mod:`~smarter.apps.core.drf.api.web.keys` is the API key manager, which issues, revokes, deletes and budgets keys.
  Its JSON is defined in :mod:`~smarter.apps.core.drf.api.web.contract`.
- :mod:`~smarter.apps.core.drf.api.web.reports` has the usage reports.
- :mod:`~smarter.apps.core.drf.api.web.urls` has the URLs of both, and of the list page, whose views are in
  :mod:`smarter.apps.core.drf.views.listview.api`.

The endpoints are for the browser of a user who is signed in, so they authenticate with the Django session.
"""
