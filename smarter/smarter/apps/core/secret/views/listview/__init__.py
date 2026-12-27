"""
The Secret list of the web console: its page, and the API that supplies its data.

The list is where a user finds the credentials that they have stored, and sees who owns each and when it expires. It
never shows a value. An administrator also sees the Secrets that members of the account share.

- :mod:`~smarter.apps.core.secret.views.listview.view` serves the page. It returns the console's ``index.html``,
  without any data.
- :mod:`~smarter.apps.core.secret.views.listview.api` returns the rows as JSON when the page requests them, and
  clones, renames and deletes a Secret.
"""
