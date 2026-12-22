# pylint: disable=W0707,W0718,W0613
"""Views for unit tests."""

from rest_framework import serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from smarter.apps.core.platform.api.helpers import (
    SmarterUnauthenticatedAPIListView,
    SmarterUnauthenticatedAPIView,
)
from smarter.apps.core.platform.api.token_authentication_helpers import (
    SmarterAuthenticatedAPIView,
    SmarterAuthenticatedListAPIView,
)
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)
faux_dict = {
    "message": "This is a test JSON response. This data is static, and it is not real.",
    "status": "success",
    "data": {"id": 1, "name": "Test User", "email": "testuser@example.com"},
}
faux_list = [
    {
        "id": i,
        **faux_dict,
        "message": f"This is a test JSON response for item {i}. This data is static, and it is not real.",
    }
    for i in range(1, 6)
]


class FauxDictSerializer(serializers.Serializer):
    """Serializer for the faux dictionary used in test views."""

    id = serializers.IntegerField()
    message = serializers.CharField()
    status = serializers.CharField()
    # a field named "data" shadows Serializer.data, which DRF's stub types as a ReturnDict.
    data = serializers.DictField()  # type: ignore[call-arg,assignment]

    def create(self, validated_data):
        """Create a new instance of the serializer."""
        return validated_data

    def update(self, instance, validated_data):
        """Update an existing instance of the serializer."""
        instance.update(validated_data)
        return instance


class TestJsonDictView(SmarterUnauthenticatedAPIView):
    """Returns a JSON dict for testing purposes."""

    def get(self, request: Request, *args, **kwargs):
        """Handle GET requests and return a faux JSON dictionary."""
        return Response(faux_dict, status=status.HTTP_200_OK)

    def post(self, request: Request, *args, **kwargs):
        """Handle POST requests and return the received data."""
        return Response(request.data, status=status.HTTP_200_OK)


class TestJsonListView(SmarterUnauthenticatedAPIListView):
    """Returns a list of JSON dicts for testing purposes."""

    serializer_class = FauxDictSerializer

    def get_queryset(self):
        """Provide a faux queryset for the view."""
        return faux_list

    def get(self, request: Request, *args, **kwargs):
        """Handle GET requests and return a faux JSON list."""
        queryset = self.get_queryset()
        return Response(queryset, status=status.HTTP_200_OK)

    def post(self, request: Request, *args, **kwargs):
        """Handle POST requests and return the received data."""
        return Response(request.data, status=status.HTTP_200_OK)


class TestJsonDictViewAuthenticated(SmarterAuthenticatedAPIView):
    """Returns a JSON dict for testing purposes."""

    def get(self, request, *args, **kwargs):
        """Handle GET requests and return a faux JSON dictionary."""
        return Response(faux_dict, status=status.HTTP_200_OK)

    def post(self, request: Request, *args, **kwargs):
        """Handle POST requests and return the received data."""
        return Response(request.data, status=status.HTTP_200_OK)


class TestJsonListViewAuthenticated(SmarterAuthenticatedListAPIView):
    """Returns a list of JSON dicts for testing purposes."""

    serializer_class = FauxDictSerializer

    def get_queryset(self):
        """Provide a faux queryset for the view."""
        return faux_list

    def get(self, request, *args, **kwargs):
        """Handle GET requests and return a faux JSON list."""
        queryset = self.get_queryset()
        return Response(queryset, status=status.HTTP_200_OK)

    def post(self, request: Request, *args, **kwargs):
        """Handle POST requests and return the received data."""
        return Response(request.data, status=status.HTTP_200_OK)
