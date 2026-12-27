"""
The API Keys pages of the web console, where users see which programs have access to Smarter in their name.

- :mod:`~smarter.apps.core.drf.views.listview`: the list of keys, at ``/authtoken/``, and the API that supplies its
  rows.
- :mod:`~smarter.apps.core.drf.views.detailview`: the page with the manifest of one key.
- :mod:`~smarter.apps.core.drf.views.email`: a preview of the email that brings a student their key, for developers.

The first two belong to the single-page console (ADR-035), so Django only returns the console's ``index.html``. The
console issues and revokes keys with :mod:`smarter.apps.core.drf.api.web.keys`.
"""
