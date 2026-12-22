"""
The broker of LLMClient manifests.

:class:`SAMLLMClientBroker` combines the classes of this package, each of which holds one part of the broker:

    - ``identity``: its state, and the LLMClient that it brokers.
    - ``conversion``: converting between the manifest and the Django ORM, and the manifest itself.
    - ``relations``: the resources that an LLMClient uses, found by name and applied to its rows.
    - ``dependencies``: the resources that use an LLMClient, and those that it uses.
    - ``commands``: the smarter cli's commands.
    - ``common``: the constants, the error class and the serializer that these modules share.

Each class extends the one before it, in this order.
"""

from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient.commands import (
    LLMClientBrokerCommands,
)
from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient.common import (
    MAX_RESULTS,
    LLMClientSerializer,
    SAMLLMClientBrokerError,
)


class SAMLLMClientBroker(LLMClientBrokerCommands):
    """
    Broker for :py:class:`SAM <smarter.lib.manifest.models.AbstractSAMMetadataBase>` LLMClient manifests.

    This class provides a high-level abstraction for managing llmclient manifests
    within the Smarter platform. It acts as the central coordinator for the
    lifecycle of llmclient manifests, bridging the gap between declarative YAML
    files and persistent application state.

    The broker is responsible for:

    - Managing the lifecycle of llmclient manifests, including loading, validation,
      and parsing of YAML files.
    - Initializing Pydantic models from manifest data to ensure robust schema
      validation and serialization.
    - Integrating with Django ORM models that represent llmclient manifests,
      supporting creation, update, deletion, and querying of database records.
    - Transforming data between Django ORM models and Pydantic models to enable
      seamless conversion between database and API representations.
    - Coordinating composite models, such as LLMClient, LLMClientAPIKey,
      LLMClientPlugin, and LLMClientExtensions, to ensure all components of an llmclient
      are synchronized according to the manifest specification.
    - Ensuring atomic and consistent application of changes using Django's
      transaction management.
    - Providing detailed logging and error handling integrated with the Smarter
      platform's diagnostics systems.

    This broker is a key component in the deployment, configuration, and
    lifecycle management of llmclients in the Smarter Framework.
    """


__all__ = ["MAX_RESULTS", "LLMClientSerializer", "SAMLLMClientBroker", "SAMLLMClientBrokerError"]
