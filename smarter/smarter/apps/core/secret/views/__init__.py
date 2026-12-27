"""
The Secret pages of the web console, where users see which credentials Smarter keeps for them.

- :mod:`~smarter.apps.core.secret.views.listview`: the list of Secrets, at ``/secret/``, and the API that supplies its
  rows.
- :mod:`~smarter.apps.core.secret.views.detailview`: the page with the manifest of one Secret, whose value is masked.

The pages belong to the single-page console (ADR-035), so their views only return the console's ``index.html``.
:mod:`~smarter.apps.core.secret.urls` maps the URLs to them.
"""
