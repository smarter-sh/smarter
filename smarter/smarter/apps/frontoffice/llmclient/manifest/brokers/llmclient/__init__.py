"""
The broker of LLMClient manifests.

:class:`SAMLLMClientBroker` combines the classes of this package. Each contains one part of the broker, and extends the
one before it, in this order:

- ``identity``: the state of the broker, and the LLMClient that it manages.
- ``conversion``: the conversion between a manifest and the Django ORM, and the manifest itself.
- ``relations``: the resources that an LLMClient uses, which are resolved by name and linked to it.
- ``dependencies``: the resources that use an LLMClient, and those that it uses.
- ``commands``: the commands of the Smarter cli.

``common`` contains the constant, the error class and the serializer that they share.
"""

from .commands import (
    LLMClientBrokerCommands,
)
from .common import (
    MAX_RESULTS,
    LLMClientSerializer,
    SAMLLMClientBrokerError,
)


class SAMLLMClientBroker(LLMClientBrokerCommands):
    """
    Broker of LLMClient manifests.

    The cli api calls one method per command. It supports ``apply``, ``describe``, ``get``, ``delete``, ``deploy``,
    ``undeploy`` and ``example_manifest``. ``prompt`` and ``logs`` raise
    :class:`~smarter.lib.manifest.broker.SAMBrokerNotImplementedError`.

    ``apply`` writes the LLMClient, its tags and the links to the resources that it uses in one transaction, so a
    manifest that names a missing Plugin, for example, changes nothing.

    The methods are defined in the classes that this one extends: see :class:`LLMClientBrokerCommands` for the commands,
    and :mod:`the package <smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient>` for the other parts.
    """


__all__ = ["MAX_RESULTS", "LLMClientSerializer", "SAMLLMClientBroker", "SAMLLMClientBrokerError"]
