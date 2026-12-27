"""
The web console's API for custom domains, mounted at ``/api/web/customdomain/``.

The console calls it to display the Custom Domain list, to clone, rename or delete a domain, and to show how much the
applications on a domain are used. It can't create or verify a domain. Those are commands of the ``smarter`` CLI.

- :mod:`~smarter.apps.core.customdomain.api.web.urls` lists all of the endpoints. Those of the list have their views in
  :mod:`smarter.apps.core.customdomain.views.listview.api`.
- :mod:`~smarter.apps.core.customdomain.api.web.reports` contains the usage reports.
"""
