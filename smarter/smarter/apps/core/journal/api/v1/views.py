"""
The views of the journal's REST API: the list of past requests, and the full record of one of them.

A security team that investigates an incident, or a script that archives the audit trail, needs the journal as data.
These views return it as JSON, under ``/api/v1/journal/``.

**What it provides**

- :class:`SAMJournalListView` returns a page of entries: who made each request, when, what it was, and its HTTP status.
- :class:`SAMJournalView` returns one entry by its key, with the complete request and response.

**How it works**

For example, a superuser wants to know who deleted an LLMClient:

1. They request ``GET /api/v1/journal/?search=delete&ordering=-createdAt``. The view returns the first 25 entries whose
   key, thing or command contains "delete", the newest first.
2. They find the entry whose ``thing`` is ``LLMClient``, and request ``GET /api/v1/journal/<key>/``. The entry's request
   document contains the URL, and so the LLMClient's name.
3. Each of the two requests sends a signal, and its receiver logs who read the journal.

**Rules**

- Only superusers may call the views, with an API key or a session. An entry can contain any user's prompts and
  manifests, so there is no narrower permission.
- The views only read. ``POST`` does the same as ``GET``.
- The JSON is that of :class:`~smarter.apps.core.journal.contract.models.SAMJournalApiPage` and
  :class:`~smarter.apps.core.journal.contract.models.SAMJournalApiEntry`, which the API's OpenAPI document publishes.
"""

from django.db.models import QuerySet
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from rest_framework.authentication import SessionAuthentication
from rest_framework.generics import ListAPIView
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from smarter.apps.core.journal.contract.models import (
    SAMJournalApiEntry,
    SAMJournalApiEntrySummary,
    SAMJournalApiPage,
)
from smarter.apps.core.journal.models import DOCUMENT_FIELDS, SAMJournal
from smarter.apps.core.journal.serializers import (
    SAMJournalMiniSerializer,
    SAMJournalSerializer,
)
from smarter.apps.core.journal.signals import (
    journal_entries_listed,
    journal_entry_accessed,
)
from smarter.apps.core.platform.api.helpers import SmarterSuperuserPermissionClass
from smarter.apps.core.platform.api.token_authentication import (
    SmarterTokenAuthentication,
)
from smarter.apps.core.platform.pagination import ListViewPagination, paginate_listview
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.API_LOGGING])

SEARCH_FIELDS = ("key", "thing", "command")
"""The fields that a search of the list matches."""

SORT_FIELDS = {
    "createdAt": "created_at",
    "user": "user__username",
    "thing": "thing",
    "command": "command",
    "statusCode": "status_code",
}
"""
The columns that the list may be sorted by.

See :data:`smarter.apps.core.platform.pagination.DEFAULT_SORT_FIELDS`.
"""


def journal_entries() -> QuerySet[SAMJournal]:
    """
    Return every journal entry, the newest first.

    :returns: The entries. The user of each is fetched in the same query, because both views return the username.
    """
    entries = SAMJournal.objects.select_related("user").order_by("-created_at")
    return entries


class SAMJournalView(APIView):
    """
    Returns the complete record of one past request: ``GET /api/v1/journal/<key>/``.

    Someone who has the key of a journal entry, from the ``metadata`` of a response or from the list, reads here exactly
    what was sent and what was answered. The response is a
    :class:`~smarter.apps.core.journal.contract.models.SAMJournalApiEntry`: the user, the thing, the command, the
    status, and the two documents.

    Only a superuser may call it, with an API key or a session. An unknown key is answered with ``404``. An entry is
    saved by a Celery worker, so the key of a response that was received a moment ago can be unknown too.

    Each read sends :data:`~smarter.apps.core.journal.signals.journal_entry_accessed`.
    """

    authentication_classes = [SmarterTokenAuthentication, SessionAuthentication]
    permission_classes = [SmarterSuperuserPermissionClass]
    serializer_class = SAMJournalSerializer

    def get_queryset(self) -> QuerySet[SAMJournal]:
        """
        Return the entries among which the view looks for the key.

        :returns: Every journal entry, with its user.
        """
        return journal_entries()

    # *args and **kwargs are a view's, which post() passes on.
    # pylint: disable=unused-argument
    def get(self, request: Request, key: str, *args, **kwargs):
        """
        Return a journal entry, and send the ``journal_entry_accessed`` signal.

        :param request: The request.
        :param key: The entry's key.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The response, whose JSON is a :class:`~smarter.apps.core.journal.contract.models.SAMJournalApiEntry`.
        :raises Http404: If no entry has this key.
        """
        journal = get_object_or_404(self.get_queryset(), key=key)
        journal_entry_accessed.send(sender=self.__class__, journal=journal, user=request.user)
        return Response(SAMJournalApiEntry.from_model(journal).model_dump(mode="json"))

    def post(self, request: Request, key: str, *args, **kwargs):
        """
        Return a journal entry, as :meth:`get` does, for a client that can only send ``POST``.

        :param request: The request.
        :param key: The entry's key.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The response of :meth:`get`.
        :raises Http404: If no entry has this key.
        """
        return self.get(request, key, *args, **kwargs)


class SAMJournalListView(ListAPIView):
    """
    Returns a page of the list of past requests: ``GET /api/v1/journal/``.

    A client uses it to find entries, by their time, thing, command or status, and then reads the one that matters with
    :class:`SAMJournalView`. The list omits the request and response documents, which can be large. The response is a
    :class:`~smarter.apps.core.journal.contract.models.SAMJournalApiPage`.

    **Query parameters**

    - ``page`` and ``page_size``: which page, from 1, and how many entries it has: 25 by default, and at most 100.
    - ``search``: text that an entry's key, thing or command contains, in upper or lower case.
    - ``ordering``: a key of :data:`SORT_FIELDS`, with a ``-`` before it for descending order, e.g. ``-statusCode``. The
      default is the newest first.

    :func:`~smarter.apps.core.platform.pagination.paginate_listview` implements them, as for every list of the web
    console.

    Only a superuser may call it, with an API key or a session. Each call sends
    :data:`~smarter.apps.core.journal.signals.journal_entries_listed`.
    """

    authentication_classes = [SmarterTokenAuthentication, SessionAuthentication]
    permission_classes = [SmarterSuperuserPermissionClass]
    serializer_class = SAMJournalMiniSerializer

    def get_queryset(self) -> QuerySet[SAMJournal]:
        """
        Return the entries of the list, without loading their documents.

        :returns: Every journal entry, with its user, the newest first.
        """
        entries = journal_entries()
        return entries.defer(*DOCUMENT_FIELDS)

    def list(self, request: Request, *args, **kwargs):
        """
        Return one page of the entries and its description, and send the ``journal_entries_listed`` signal.

        :param request: The request, whose query parameters choose the page, the search and the order.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The response, whose JSON is a :class:`~smarter.apps.core.journal.contract.models.SAMJournalApiPage`.
        """
        page, pagination = paginate_listview(
            request, self.get_queryset(), search_fields=SEARCH_FIELDS, sort_fields=SORT_FIELDS
        )
        journal_entries_listed.send(sender=self.__class__, user=request.user, count=pagination["count"])
        logger.debug("user: %s, pagination: %s", request.user, pagination)
        summaries = [SAMJournalApiEntrySummary.from_model(journal) for journal in page]
        response = SAMJournalApiPage(
            objects=summaries,
            pagination=ListViewPagination.model_validate(pagination),
        )
        return JsonResponse(response.model_dump(mode="json"))

    def post(self, request: Request, *args, **kwargs):
        """
        Return one page of the entries, as ``GET`` does, for a client that can only send ``POST``.

        The page, the search and the order are query parameters here too. The request's body is not read.

        :param request: The request.
        :param args: Passed to :meth:`list`.
        :param kwargs: Passed to :meth:`list`.
        :returns: The response of :meth:`list`.
        """
        return self.list(request, *args, **kwargs)
