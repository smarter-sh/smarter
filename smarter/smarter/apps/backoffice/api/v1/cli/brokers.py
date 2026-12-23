# pylint: disable=W0613
"""
Smarter API command-line interface Brokers.

These are the broker classes
that implement the broker service pattern for an underlying object. Brokers
receive a Yaml manifest representation of a model, convert this to a Pydantic
model, and then instantiate the appropriate Python class that performs
the necessary operations to facilitate cli requests that include:

    - delete
    - deploy
    - describe
    - get
    - logs
    - manifest
    - undeploy
"""

from typing import Optional, Type
from urllib.parse import urlparse

from smarter.apps.core.account.models import MetaDataWithOwnershipModel
from smarter.apps.core.identity.manifest.brokers.owned import (
    NOT_OWNED_RESOURCES,
    owned_models,
)
from smarter.apps.core.manifest.broker import AbstractBroker
from smarter.apps.core.platform.sam import registry
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.API_LOGGING, SmarterWaffleSwitches.MANIFEST_LOGGING]
)


class Brokers:
    """
    The Broker service pattern for the Smarter Broker Model.

    This class provides the mapping and logic for selecting the correct Broker
    implementation based on the manifest ``Kind``. Brokers are used throughout
    the ``api/v1/cli`` interface to process Smarter YAML manifests and to
    facilitate common CLI operations, including:

        - ``apply``
        - ``delete``
        - ``deploy``
        - ``describe``
        - ``get``
        - ``manifest``
        - ``example``
        - ``status``
        - ``undeploy``
        - ``logs``
        - ``schema``

    Each Broker is responsible for brokering the correct implementation class
    for a given operation by analyzing the manifest's ``Kind`` field. This
    enables a unified interface for handling different resource types in the
    Smarter platform.

    Key Methods
    -----------
    get_broker(kind: str) -> Optional[Type[AbstractBroker]]:
        Returns the Broker class definition for the given manifest kind.
        The lookup is case-insensitive.

    Usage
    -----
    Brokers are primarily used for processing Smarter YAML manifests in CLI
    workflows. By calling :meth:`get_broker`, you can retrieve the appropriate
    Broker class to handle a specific resource type.

    Example
    -------
    >>> broker_cls = Brokers.get_broker("Account")
    >>> broker = broker_cls()
    >>> broker.describe(...)
    """

    NOT_OWNED_RESOURCES: tuple[str, ...] = NOT_OWNED_RESOURCES
    """The kinds whose rows have an owner, but aren't resources that the owner manages.

    See :func:`owned_models`.
    """

    @classmethod
    def owned_models(cls) -> tuple[tuple[Optional[str], Type[MetaDataWithOwnershipModel]], ...]:
        """
        The models of every kind of resource that a user owns.

        See :func:`smarter.apps.core.identity.manifest.brokers.owned.owned_models`.

        :returns: (kind, model) pairs. The kind is None for a model that several kinds share.
        """
        return owned_models()

    @classmethod
    def get_broker(cls, kind: str) -> Optional[Type[AbstractBroker]]:
        """
        Return the broker class of a kind, whatever its case, from the registry of SAM brokers.

        See :mod:`smarter.apps.core.platform.sam.registry`.

        :param kind: The kind, e.g. ``Guardrail`` or ``guardrail``.
        :returns: The broker class, or None if no app registered a broker for the kind.
        """
        return registry.get_broker(kind)

    @classmethod
    def to_camel_case(cls, snake_str):
        """
        Convert a snake_case string to camelCase, e.g. ``chat_history`` to ``chatHistory``.

        :param snake_str: The snake_case string.
        :returns: The camelCase string.
        """
        components = snake_str.split("_")
        return components[0] + "".join(x.title() for x in components[1:])

    @classmethod
    def get_broker_kind(cls, kind: str) -> Optional[str]:
        """
        Case insensitive broker kind getter.

        Returns the kind, as SAMKinds spells it, of the registered broker for the given kind.
        """
        if not kind:
            return None

        # remove trailing 's' from kind if it exists
        if kind.endswith("s"):
            kind = kind[:-1]

        # ensure kind is in camel case
        kind = cls.to_camel_case(kind)
        lower_kind = kind.lower()

        # perform a lower case search to find and return the original key
        # in the registry
        for key in registry.registered_kinds():
            if key.lower() == lower_kind:
                return key
        return None

    @classmethod
    def all_brokers(cls) -> list[str]:
        """The kinds of every registered broker."""
        return registry.registered_kinds()

    @classmethod
    def from_url(cls, url) -> Optional[str]:
        """
        Returns the kind of broker from the given URL.

        This is used to
        determine the broker to use when the kind is not provided in the
        request.

        example: http://localhost:9357/api/v1/cli/example_manifest/account/
        returns: "Account"
        """
        parsed_url = urlparse(url)
        if parsed_url:
            slugs = parsed_url.path.split("/")
            if "api" not in slugs:
                return None
            for slug in slugs:
                this_slug = str(slug).lower()
                kind = cls.get_broker_kind(this_slug)
                if kind:
                    return kind
        logger.warning("could not extract manifest kind from URL: %s", url)
        return None


__all__ = ["Brokers"]
