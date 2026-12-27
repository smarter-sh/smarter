"""
Converts the name, description, version, tags and annotations of a resource to JSON.

Every resource on Smarter has these fields, from :class:`~smarter.apps.core.platform.models.MetaDataModel`, and a client
should find them in the same form in every response. :class:`MetaDataModelSerializer` is the base class with which the
serializers of the resources achieve that. The serializers themselves, and the base class for a resource that has an
owner, are in :mod:`smarter.apps.core.account.serializers` and in the resources' own apps.
"""

from typing import Union

from rest_framework import serializers
from taggit.serializers import TaggitSerializer, TagListSerializerField

from smarter.lib.django.camel_case_serializer import SmarterCamelCaseSerializer

from .models import MetaDataModel


class MetaDataModelSerializer(TaggitSerializer, SmarterCamelCaseSerializer):
    """
    The JSON of what every named resource has in common, on which the serializer of each resource is based.

    A list of Guardrails and a list of Secrets both show a name, a description, tags and the date of the last change.
    This class defines how these fields are written, and a subclass adds what is particular to its resource. The account
    app's serializers of users, accounts and budgets extend it directly. The serializer of a resource that a user owns
    extends :class:`~smarter.apps.core.account.serializers.MetaDataWithOwnershipModelSerializer`, which adds the owner.

    The keys of the JSON are camelCase, e.g. ``createdAt``.

    **Fields**

    - ``id`` and ``hashed_id``: the row's primary key, and the short code for it that URLs use. Read only.
    - ``name``, ``description`` and ``version``: as in the manifest. Only the name is required.
    - ``tags``: a list of strings, e.g. ``["biology", "homework"]``.
    - ``annotations``: the pairs of key and value that other software attached to the resource.
    - ``created_at`` and ``updated_at``: when the row was created and last saved. Read only.

    A subclass declares its own ``Meta``, with its ``model``, and with the ``fields`` to include.
    """

    # from TimestampedModel
    id = serializers.IntegerField(read_only=True)
    hashed_id = serializers.CharField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)

    # from MetaDataModel
    name = serializers.CharField(required=True)
    description = serializers.CharField(required=False, allow_blank=True)
    version = serializers.CharField(required=False, allow_blank=True)
    tags = TagListSerializerField(required=True)
    annotations = serializers.JSONField(required=True)

    # pylint: disable=missing-class-docstring
    class Meta:
        model = MetaDataModel
        # List all fields you want to expose. Adjust as needed. A subclass may use "__all__".
        fields: Union[str, list[str]] = [
            "id",
            "hashed_id",
            "name",
            "description",
            "version",
            "tags",
            "annotations",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]
