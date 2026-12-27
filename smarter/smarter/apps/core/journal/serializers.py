"""
The Django REST Framework serializers of journal entries, for the journal's REST API.

A journal entry can be shown in two sizes. Whoever looks for a request needs one line for each, and whoever investigates
it needs everything that was sent and answered. There is a serializer for each:

- :class:`SAMJournalMiniSerializer` has the fields of a list.
- :class:`SAMJournalSerializer` adds the request and response documents.

The views in :mod:`smarter.apps.core.journal.api.v1.views` declare them as their ``serializer_class``. The JSON that a
client receives is built with the Pydantic models of :mod:`smarter.apps.core.journal.contract.models`, which the API's
OpenAPI document publishes. The two have the same fields, in camelCase, and a test compares them.
"""

from typing import Union

from django.contrib.auth.models import User
from rest_framework import serializers

from smarter.lib.django.camel_case_serializer import (
    SmarterCamelCaseSerializer,
)

from .models import SAMJournal


class SAMJournalSerializer(SmarterCamelCaseSerializer):
    """
    A complete journal entry as JSON: who made a request, what was sent, and what was answered.

    :class:`~smarter.apps.core.journal.api.v1.views.SAMJournalView` declares it as its serializer. It is meant for one
    entry at a time, and for superusers, because the documents contain what people wrote. The caller's cookies and API
    key are never among them: see :class:`~smarter.lib.django.http.serializers.HttpAnonymousRequestSerializer`. For a
    list, use :class:`SAMJournalMiniSerializer`.

    **Fields**

    - ``key``: the entry's id, 64 hexadecimal characters.
    - ``createdAt``: when the response was made.
    - ``user``: the username of the person who made the request, or null for an anonymous request.
    - ``thing`` and ``command``: the noun and the verb of the request, e.g. ``Guardrail`` and ``apply``.
    - ``request``: the HTTP request, with its credentials redacted.
    - ``response``: the JSON body of the response.
    - ``statusCode``: the HTTP status of the response.

    All fields are read-only, because Smarter never changes a journal entry.

    **Example**

    .. code-block:: python

        from smarter.apps.core.journal.serializers import SAMJournalSerializer

        data = SAMJournalSerializer(journal).data
    """

    # what SlugRelatedField() returns: DRF's RelatedField.__new__ makes a ManyRelatedField when many=True.
    user: "Union[serializers.RelatedField[User, str, str], serializers.ManyRelatedField]" = (
        serializers.SlugRelatedField(read_only=True, slug_field="username")
    )

    # pylint: disable=missing-class-docstring
    class Meta:
        model = SAMJournal
        fields = ["key", "created_at", "user", "thing", "command", "request", "response", "status_code"]
        read_only_fields = fields


class SAMJournalMiniSerializer(SmarterCamelCaseSerializer):
    """
    A journal entry as one line of a list: who made a request, when, what it was, and how it ended.

    :class:`~smarter.apps.core.journal.api.v1.views.SAMJournalListView` declares it as its serializer. The request and
    response documents are left out, because they can be large, and because a list shouldn't expose what people wrote.
    Defer them in the query too:

    .. code-block:: python

        from smarter.apps.core.journal.models import DOCUMENT_FIELDS, SAMJournal
        from smarter.apps.core.journal.serializers import SAMJournalMiniSerializer

        entries = SAMJournal.objects.select_related("user").defer(*DOCUMENT_FIELDS)
        data = SAMJournalMiniSerializer(entries, many=True).data

    **Fields**

    - ``key``: the entry's id, with which :class:`SAMJournalSerializer`'s view returns the rest.
    - ``createdAt``: when the response was made.
    - ``user``: the username of the person who made the request, or null for an anonymous request.
    - ``thing`` and ``command``: the noun and the verb of the request, e.g. ``Guardrail`` and ``apply``.
    - ``statusCode``: the HTTP status of the response.

    All fields are read-only.
    """

    # what SlugRelatedField() returns: DRF's RelatedField.__new__ makes a ManyRelatedField when many=True.
    user: "Union[serializers.RelatedField[User, str, str], serializers.ManyRelatedField]" = (
        serializers.SlugRelatedField(read_only=True, slug_field="username")
    )

    # pylint: disable=missing-class-docstring
    class Meta:
        model = SAMJournal
        fields = ["key", "created_at", "user", "thing", "command", "status_code"]
        read_only_fields = fields
