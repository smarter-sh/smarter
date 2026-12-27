"""
The URLs of the journal's REST API, which :mod:`smarter.apps.backoffice.api.v1.urls` mounts at ``/api/v1/journal/``.

- ``/api/v1/journal/`` is a page of the list of entries, without their documents.
- ``/api/v1/journal/<key>/`` is one entry, with its request and response. The key is the one that a client receives in
  the ``metadata`` of each journaled response, so a client that kept the response can find its record.

Only superusers may call them. See :mod:`smarter.apps.core.journal.api.v1.views`.
"""

from django.urls import path

from smarter.apps.core.journal.const import namespace
from smarter.common.utils import to_snake_case

from .views import SAMJournalListView, SAMJournalView

app_name = namespace


class SAMJournalApiV1ReverseViews:
    """
    The names of the journal API's URLs, with which other code builds a URL without writing its path.

    A path may change in a later version, and a name stays the same. Each name is derived from the class name of its
    view, e.g. ``sam_journal_view``. The class is a set of constants, and is never instantiated.

    - ``namespace``: the namespace under which the API is mounted, which precedes a name in
      :func:`~django.urls.reverse`.
    - ``list_view``: the list of entries.
    - ``journal_view``: one entry. Its URL also needs the entry's ``key``.

    .. code-block:: python

        from django.urls import reverse

        names = SAMJournalApiV1ReverseViews
        reverse(f"{names.namespace}:{names.journal_view}", kwargs={"key": journal.key})
    """

    namespace = "api:v1:journal"

    list_view = to_snake_case(SAMJournalListView.__name__)
    journal_view = to_snake_case(SAMJournalView.__name__)


urlpatterns = [
    path("", SAMJournalListView.as_view(), name=SAMJournalApiV1ReverseViews.list_view),
    path("<str:key>/", SAMJournalView.as_view(), name=SAMJournalApiV1ReverseViews.journal_view),
]
