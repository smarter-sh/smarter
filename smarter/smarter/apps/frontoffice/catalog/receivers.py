"""Django signal receivers of the Catalog app."""

from smarter.lib.django.listview import connect_listview_cache

# the list view's cached pages are stale when a Catalog changes. See smarter.lib.django.listview.
connect_listview_cache("Catalog", "catalog.Catalog")
