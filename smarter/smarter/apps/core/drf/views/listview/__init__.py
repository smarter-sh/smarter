"""
The API key list of the web console: its page, and the API that supplies its rows.

A user comes to the list to find a key, to see when each was last used, and to clone, rename or delete one. It shows
the keys that the user owns and, to an administrator, those of the accounts that they administer.

- :mod:`~smarter.apps.core.drf.views.listview.view` serves the page, at ``/authtoken/``. It returns the console's
  ``index.html``, without any data.
- :mod:`~smarter.apps.core.drf.views.listview.api` returns the rows as JSON, and performs the actions on them.

The token of a key is never in the list, because Smarter stores only its digest.
"""
