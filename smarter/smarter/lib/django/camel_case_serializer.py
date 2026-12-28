"""
Serialize Django models with camelCase keys, which JavaScript and the manifests use.

Python names are in snake_case, whereas the fields of a manifest and of the web console's api are in camelCase, e.g.
``created_at`` and ``createdAt``. A serializer that inherits from :class:`SmarterCamelCaseSerializer` is written with
the names of the model's fields, and its output contains the converted names.
"""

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

    Sphinx imports modules without a complete Django environment, in which the context of a serializer isn't available.

    :returns: True if the ``sphinx`` module is loaded.
    """
    return "sphinx" in sys.modules


class SmarterCamelCaseSerializer(serializers.ModelSerializer):
    """
    A ``ModelSerializer`` whose output has camelCase keys.

    Only the top-level keys are converted. A nested serializer converts its own keys if it inherits from this class too.
    Input isn't converted, so the class is suitable only for reading.

    .. code-block:: python

        class SecretSerializer(SmarterCamelCaseSerializer):
            class Meta:
                model = Secret
                fields = ["name", "created_at"]

        SecretSerializer(secret).data
        # {"name": "openai_api_key", "createdAt": "2026-01-05T09:30:00Z"}
    """

    request: Optional[HttpRequest]
    """The request for which the instance is serialized, from the serializer's context, or None if the context has none."""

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
        Serialize a model instance, and convert the keys of the result to camelCase.

        :param instance: The model instance.
        :returns: The serialized fields, keyed by their camelCase names. The values aren't changed.
        """
        representation = super().to_representation(instance)
        new_representation = {}
        for key, value in representation.items():
            # double check that the key is a snake_case string before converting to camelCase
            snake_key = to_snake_case(key)
            camel_key = to_camel_case(snake_key)
            new_representation[camel_key] = value
        return new_representation
