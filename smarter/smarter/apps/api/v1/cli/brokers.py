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

from typing import Dict, Optional, Type
from urllib.parse import urlparse

from smarter.apps.account.manifest.brokers.account import SAMAccountBroker
from smarter.apps.account.manifest.brokers.budget import SAMBudgetBroker
from smarter.apps.account.manifest.brokers.user import SAMUserBroker
from smarter.apps.api.v1.manifests.enum import SAMKinds
from smarter.apps.connection.manifest.brokers.api_connection import (
    SAMApiConnectionBroker,
)
from smarter.apps.connection.manifest.brokers.sql_connection import (
    SAMSqlConnectionBroker,
)
from smarter.apps.customdomain.manifest.brokers.custom_domain import (
    SAMCustomDomainBroker,
)
from smarter.apps.guardrail.manifest.brokers.guardrail import SAMGuardrailBroker
from smarter.apps.interview.manifest.brokers.interview import SAMInterviewBroker
from smarter.apps.llmclient.manifest.brokers.llmclient import SAMLLMClientBroker
from smarter.apps.llmhost.manifest.brokers.llmhost import SAMLLMHostBroker
from smarter.apps.llmhost.manifest.brokers.llmhost_compute import (
    SAMLLMHostComputeBroker,
)
from smarter.apps.llmtool.manifest.brokers.api_plugin import SAMApiPluginBroker
from smarter.apps.llmtool.manifest.brokers.image_search_plugin import (
    SAMImageSearchPluginBroker,
)
from smarter.apps.llmtool.manifest.brokers.skill_plugin import SAMSkillPluginBroker
from smarter.apps.llmtool.manifest.brokers.sql_plugin import SAMSqlPluginBroker
from smarter.apps.llmtool.manifest.brokers.static_plugin import SAMStaticPluginBroker
from smarter.apps.llmtool.manifest.brokers.websearch_plugin import (
    SAMWebsearchPluginBroker,
)
from smarter.apps.mcpclient.manifest.brokers.mcpclient import SAMMCPClientBroker
from smarter.apps.orchestrator.manifest.brokers.orchestrator import (
    SAMOrchestratorBroker,
)
from smarter.apps.prompt.manifest.brokers.prompt import SAMPromptBroker
from smarter.apps.provider.manifest.brokers.provider import SAMProviderBroker
from smarter.apps.proxy.manifest.brokers.proxy import SAMProxyBroker
from smarter.apps.secret.manifest.brokers.secret import SAMSecretBroker
from smarter.apps.vectorsearch.manifest.brokers.vectorsearch import (
    SAMVectorsearchBroker,
)
from smarter.apps.vectorstore.manifest.brokers.vectorstore import SAMVectorstoreBroker
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.drf.manifest.brokers.auth_token import SAMSmarterAuthTokenBroker
from smarter.lib.manifest.broker import AbstractBroker  # BrokerNotImplemented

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

    _brokers: Dict[str, Type[AbstractBroker]] = {
        SAMKinds.ACCOUNT.value: SAMAccountBroker,
        SAMKinds.API_CONNECTION.value: SAMApiConnectionBroker,
        SAMKinds.API_PLUGIN.value: SAMApiPluginBroker,
        SAMKinds.AUTH_TOKEN.value: SAMSmarterAuthTokenBroker,
        SAMKinds.BUDGET.value: SAMBudgetBroker,
        SAMKinds.CUSTOM_DOMAIN.value: SAMCustomDomainBroker,
        SAMKinds.GUARDRAIL.value: SAMGuardrailBroker,
        SAMKinds.INTERVIEW.value: SAMInterviewBroker,
        SAMKinds.LLM_CLIENT.value: SAMLLMClientBroker,
        SAMKinds.LLM_HOST.value: SAMLLMHostBroker,
        SAMKinds.LLM_HOST_COMPUTE.value: SAMLLMHostComputeBroker,
        SAMKinds.MCP_CLIENT.value: SAMMCPClientBroker,
        SAMKinds.PROMPT.value: SAMPromptBroker,
        SAMKinds.PROVIDER.value: SAMProviderBroker,
        SAMKinds.PROXY.value: SAMProxyBroker,
        SAMKinds.ORCHESTRATOR.value: SAMOrchestratorBroker,
        SAMKinds.SECRET.value: SAMSecretBroker,
        SAMKinds.SKILL_PLUGIN.value: SAMSkillPluginBroker,
        SAMKinds.SQL_PLUGIN.value: SAMSqlPluginBroker,
        SAMKinds.SQL_CONNECTION.value: SAMSqlConnectionBroker,
        SAMKinds.STATIC_PLUGIN.value: SAMStaticPluginBroker,
        SAMKinds.USER.value: SAMUserBroker,
        SAMKinds.VECTORSTORE.value: SAMVectorstoreBroker,
        SAMKinds.VECTORSEARCH.value: SAMVectorsearchBroker,
        SAMKinds.WEBSEARCH_PLUGIN.value: SAMWebsearchPluginBroker,
        SAMKinds.IMAGE_SEARCH_PLUGIN.value: SAMImageSearchPluginBroker,
    }

    @classmethod
    def _lower_brokers(cls):
        return {k.lower(): v for k, v in cls._brokers.items()}

    @classmethod
    def get_broker(cls, kind: str) -> Optional[Type[AbstractBroker]]:
        """Case insensitive broker getter."""
        return cls._brokers.get(kind) or cls._lower_brokers().get(kind.lower())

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

        Returns the original SAMKinds
        key string from cls._brokers for the given kind.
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
        # in the cls._brokers dictionary
        for key in cls._brokers:
            if key.lower() == lower_kind:
                return key
        return None

    @classmethod
    def all_brokers(cls) -> list[str]:
        """The kinds of every registered broker."""
        return list(cls._brokers.keys())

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


# an internal self-check to ensure that all SAMKinds have a Broker implementation
if not all(item in SAMKinds.all() for item in Brokers.all_brokers()):
    brokers_keys = set(Brokers.all_brokers())
    samkinds_values = set(SAMKinds.all())
    difference = brokers_keys.difference(samkinds_values)
    difference_list = list(difference)
    missing = difference_list[0] if len(difference_list) == 1 else str(difference_list)
    raise SmarterConfigurationError(f"The following broker(s) is missing from the master BROKERS dictionary: {missing}")
