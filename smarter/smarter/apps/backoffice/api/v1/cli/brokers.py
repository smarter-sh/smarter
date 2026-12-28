# pylint: disable=W0613
"""
How the cli api finds the broker of a kind of resource.

A broker is the class that carries out the cli's commands for one kind: it validates the kind's manifest, and creates,
describes, lists, deploys or deletes its resources. Each app registers the brokers of its own kinds in
:mod:`smarter.apps.core.platform.sam.registry`, and :class:`Brokers` reads them from there, so that the api knows no
app's broker by name.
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
    Finds the broker class of a kind, by the kind's name in any case, or in a url.

    .. code-block:: python

        broker_class = Brokers.get_broker("LLMClient")
        broker = broker_class(request=request, user_profile=user_profile, kind="LLMClient", name="my-client")
        response = broker.describe(request)
    """

    NOT_OWNED_RESOURCES: tuple[str, ...] = NOT_OWNED_RESOURCES
    """The kinds whose rows have an owner, but aren't resources that the owner manages.

    See :meth:`owned_models`.
    """

    @classmethod
    def owned_models(cls) -> tuple[tuple[Optional[str], Type[MetaDataWithOwnershipModel]], ...]:
        """
        Return the models of every kind of resource that a user owns.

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
        Return a kind's name as Smarter spells it, from the name in any case, singular or plural.

        .. code-block:: python

            Brokers.get_broker_kind("llmclients")   # "LLMClient"
            Brokers.get_broker_kind("sql_plugin")   # "SqlPlugin"
            Brokers.get_broker_kind("unknown")      # None

        A plural is recognized only by its final ``s``, so ``proxies`` is not found.

        :param kind: The name.
        :returns: The kind, or None if no broker is registered for it.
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
        """
        Return the kinds that have a broker.

        :returns: The kinds, e.g. ``["Account", "ApiConnection", ...]``.
        """
        return registry.registered_kinds()

    @classmethod
    def from_url(cls, url) -> Optional[str]:
        """
        Return the kind that a url of the api names, for a request that doesn't state it elsewhere.

        .. code-block:: python

            Brokers.from_url("http://localhost:9357/api/v1/cli/example_manifest/account/")   # "Account"

        :param url: The url.
        :returns: The kind, or None, with a warning in the log if the url is the api's but has no kind.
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
