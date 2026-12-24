"""Django signal receivers of the Catalog app."""

from smarter.lib.django.listview_cache import connect_listview_cache

# the list view's cached pages are stale when a Catalog changes. See smarter.apps.core.account.api.web.listview.
connect_listview_cache("Catalog", "catalog.Catalog")
