"""A base serializer for APIs whose JSON keys are in camelCase."""

import sys
from typing import Optional

from django.http import HttpRequest
from rest_framework import serializers

from smarter.common.utils import to_camel_case, to_snake_case
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


def is_sphinx_build() -> bool:
    """
    Return whether the code is being imported by a Sphinx documentation build.

    :returns: True if the ``sphinx`` module is loaded.
    """
    return "sphinx" in sys.modules


class SmarterCamelCaseSerializer(serializers.ModelSerializer):
    """A ``ModelSerializer`` that converts the names of its fields to camelCase in the output."""

    request: Optional[HttpRequest]

    def __init__(self, *args, **kwargs):
        """
        Initialize the serializer, and set ``request`` from its context.

        :param args: Positional arguments for ``ModelSerializer``.
        :param kwargs: Keyword arguments for ``ModelSerializer``.
        """
        super().__init__(*args, **kwargs)

        # Get the request from the context if available, while
        # guarding against Sphinx autodoc generation issues.
        if is_sphinx_build():
            self.request = None
        else:
            context = getattr(self, "context", None)
            if isinstance(context, dict):
                self.request = context.get("request", None)
            else:
                self.request = None

    def to_representation(self, instance):
        """
        Serialize a model instance, with camelCase keys.

        :param instance: The model instance.
        :returns: The serialized instance.
        """
        representation = super().to_representation(instance)
        new_representation = {}
        for key, value in representation.items():
            # double check that the key is a snake_case string before converting to camelCase
            snake_key = to_snake_case(key)
            camel_key = to_camel_case(snake_key)
            new_representation[camel_key] = value
        return new_representation
