"""Django signal receivers of the Interview app."""

from smarter.lib.django.listview import connect_listview_cache

# the list view's cached pages are stale when the resources that it shows change: an Interview, or an LLMClient that
# starts or stops using one, which decides whether it may be deleted. See smarter.lib.django.listview.
connect_listview_cache("Interview", "interview.Interview", "llmclient.LLMClient")
