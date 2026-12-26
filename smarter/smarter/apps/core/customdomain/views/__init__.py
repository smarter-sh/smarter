"""
The Custom Domain pages of the web console, where users see their domains and what each one is still waiting for.

- :mod:`~smarter.apps.core.customdomain.views.listview`: the list of domains, at ``/customdomain/``, and the API that
  supplies its rows.
- :mod:`~smarter.apps.core.customdomain.views.detailview`: the page with the manifest of one domain.

The pages belong to the single-page console (ADR-035), so their views only return the console's ``index.html``.
:mod:`smarter.apps.core.customdomain.urls` maps the URLs to them.
"""
