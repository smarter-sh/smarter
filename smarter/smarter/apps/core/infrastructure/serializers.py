"""
The serializer of the infrastructure app: the ledger's rows as JSON, for the web console.

:mod:`smarter.apps.core.infrastructure.views.listview` uses it for the rows of the Infrastructure Resource list.
"""

from smarter.lib.django.camel_case_serializer import (
    SmarterCamelCaseSerializer,
)

from .models import InfrastructureResource


class InfrastructureResourceSerializer(SmarterCamelCaseSerializer):
    """
    Serialize a row of the ledger of cloud resources for the web console.

    A row is an :class:`~smarter.apps.core.infrastructure.models.InfrastructureResource`.
    :class:`~smarter.apps.core.infrastructure.views.listview.InfrastructureResourceListApiView` serializes one page of
    rows with it. Every field of the model is included, under a camelCase name, e.g. ``resourceType`` for
    ``resource_type``.

    .. code-block:: python

        from smarter.apps.core.infrastructure.serializers import InfrastructureResourceSerializer

        data = InfrastructureResourceSerializer(resource).data
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        model = InfrastructureResource
        fields = "__all__"
