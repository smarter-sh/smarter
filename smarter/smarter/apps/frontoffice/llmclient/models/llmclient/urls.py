"""The urls of an LLMClient: where it answers, and its pages and apis on the platform."""

import warnings
from typing import Optional
from urllib.parse import urljoin, urlparse

from django.conf import settings

from smarter.apps.frontoffice.llmclient.models.llmclient.hosts import LLMClientHosts
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.shortcuts import reverse
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle.switches import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])


class LLMClientUrls(LLMClientHosts):
    """The LLMClient's urls, and its mode: which of its hosts a url is on."""

    # pylint: disable=C0115
    class Meta:
        abstract = True

    class Modes:
        """
        LLMClient API Modes.

        Defines the operational mode of the LLMClient instance.
        Also affects the url scheme and hostname used to access the LLMClient API.
        """

        SANDBOX = "sandbox"
        CUSTOM = "custom"
        DEFAULT = "default"
        UNKNOWN = "unknown"

    class Schemes:
        """LLMClient API Schemes."""

        HTTP = "http"
        HTTPS = "https"

    @property
    def default_url(self) -> str:
        """
        The default URL for the LLMClient: the url at which it answers once it is deployed.

        Its host is :attr:`default_url_host`, which is :attr:`default_host` except in local Docker.
        DNS records, ingresses and certificates use :attr:`default_host`, never this url.

        example 'https://example.1234-5678-9012.alpha.api.example.com'

        :returns: default URL
        :rtype: str
        """
        url = SmarterValidator.urlify(self.default_url_host, environment=smarter_settings.environment)
        return url  # type: ignore[return-value]

    @property
    def custom_url(self) -> Optional[str]:
        """
        The custom URL for the LLMClient.

        example 'https://example.example.com'

        :returns: custom URL
        :rtype: Optional[str]
        """
        if self.custom_host:
            return SmarterValidator.urlify(self.custom_host, environment=smarter_settings.environment)  # type: ignore[return-value]
        return None

    @property
    def sandbox_url(self) -> str:
        """
        The sandbox URL for the LLMClient.

        This is the URL that is used when
        the LLMClient is in sandbox mode. For example, when the LLMClient is
        being used in the Smarter Workbench. maps to "<int:llmclient_id>/"

        example: 'https://alpha.platform.smarter.sh/workbench/llm-clients/<str:hashed_id>/'

        :returns: sandbox URL
        :rtype: str
        """
        # pylint: disable=C0415
        from smarter.apps.backoffice.prompt.urls import PromptReverseNames

        path = reverse(f"{PromptReverseNames.namespace}:{PromptReverseNames.sandbox_by_hashed_id}", kwargs={"hashed_id": self.hashed_id}, urlconf=settings.ROOT_URLCONF)  # type: ignore[arg-type]
        url = urljoin(smarter_settings.environment_url, path)
        url = SmarterValidator.urlify(url, environment=smarter_settings.environment)  # type: ignore[return-value]
        return url

    @property
    def manifest_url(self) -> str:
        """
        The URL for the LLMClient's manifest file. This is used for integration with external platforms that require a manifest URL.

        example: 'https://alpha.platform.smarter.sh/workbench/llm-clients/<str:hashed_id>/manifest/'

        :returns: manifest URL
        :rtype: str
        """
        # pylint: disable=C0415
        from smarter.apps.backoffice.prompt.urls import PromptReverseNames

        path = reverse(f"{PromptReverseNames.namespace}:{PromptReverseNames.manifest_by_hashed_id}", kwargs={"hashed_id": self.hashed_id}, urlconf=settings.ROOT_URLCONF)  # type: ignore[arg-type]
        url = urljoin(smarter_settings.environment_url, path)
        url = SmarterValidator.urlify(url, environment=smarter_settings.environment)  # type: ignore[return-value]
        return url

    @property
    def workbench_url(self) -> str:
        """
        The URL of the LLMClient's Prompt Engineer's Workbench, in the web console.

        example: 'https://alpha.platform.smarter.sh/workbench/llm-clients/<str:hashed_id>/prompt/'

        :returns: workbench URL
        :rtype: str
        """
        # pylint: disable=C0415
        from smarter.apps.backoffice.prompt.urls import PromptReverseNames

        path = reverse(f"{PromptReverseNames.namespace}:{PromptReverseNames.chat_by_hashed_id}", kwargs={"hashed_id": self.hashed_id}, urlconf=settings.ROOT_URLCONF)  # type: ignore[arg-type]
        url = urljoin(smarter_settings.environment_url, path)
        url = SmarterValidator.urlify(url, environment=smarter_settings.environment)  # type: ignore[return-value]
        return url

    @property
    def url(self) -> str:
        """
        The URL for the LLMClient depending on its deployment status.

        example: 'https://my-llmclient.1234-5678-9012.alpha.api.example.com' (custom, deployed)

        :returns: URL
        :rtype: str
        """
        if self.deployed:
            return self.custom_url or self.default_url
        return self.sandbox_url

    @property
    def url_llmclient(self) -> str:
        """
        The Smarter Api url returned by PromptConfigView.config() as the key, "url_llmclient".

        This url is consumed by React.js app for http requests on new prompts.

        maps to "<int:llmclient_id>/prompt/"
        example: "http://localhost:9357/api/v1/llm-clients/5174/prompt/"

        :returns: URL for llmclient API
        :rtype: str
        """
        # pylint: disable=C0415
        from smarter.apps.frontoffice.llmclient.api.v1.urls import (
            LLMClientApiV1ReverseViews,
        )

        path = reverse(
            f"{LLMClientApiV1ReverseViews.namespace}:{LLMClientApiV1ReverseViews.default_llmclient_api_view_by_hashed_id}",
            kwargs={"hashed_id": self.hashed_id},
            urlconf=settings.ROOT_URLCONF,
        )

        url = urljoin(smarter_settings.environment_url, path)
        url = SmarterValidator.urlify(url, environment=smarter_settings.environment)  # type: ignore[return-value]
        if not isinstance(url, str):
            raise SmarterValueError("LLMClient.url_llmclient is not a valid string")

        return url

    @property
    def url_chat_config(self) -> str:
        """
        The Smarter Api url for the Prompt config json dict.

        The React.js app requests this url during react app startup
        to retrieve the UI configuration for the llmclient.

        maps to "<int:llmclient_id>/config/"
        example: "http://localhost:9357/api/v1/llm-clients/5174/config/"

        :returns: URL for llmclient config API
        :rtype: str
        """
        # pylint: disable=C0415
        from smarter.apps.frontoffice.llmclient.api.v1.urls import (
            LLMClientApiV1ReverseViews,
        )

        path = reverse(
            f"{LLMClientApiV1ReverseViews.namespace}:{LLMClientApiV1ReverseViews.chat_config_view_by_hashed_id}",
            kwargs={"hashed_id": self.hashed_id},
            urlconf=settings.ROOT_URLCONF,
        )
        url = urljoin(smarter_settings.environment_url, path)
        url = SmarterValidator.urlify(url, environment=smarter_settings.environment)  # type: ignore[return-value]
        return url

    @property
    def url_chatapp(self) -> str:
        """
        (Deprecated) The Smarter Api url for the ChatApp endpoint.

        This url is used by the React.js app
        to load the ChatApp web page.

        maps to "prompt/"
        """
        warnings.warn(
            "LLMClient.url_chatapp is deprecated and will be removed in a future release.",
            DeprecationWarning,
            stacklevel=2,
        )
        # pylint: disable=C0415
        from smarter.apps.backoffice.prompt.urls import PromptReverseNames

        path = reverse(f"{PromptReverseNames.namespace}:{PromptReverseNames.chat_by_hashed_id}", kwargs={"hashed_id": self.hashed_id}, urlconf=settings.ROOT_URLCONF)  # type: ignore[arg-type]
        url = urljoin(smarter_settings.environment_url, path)
        url = SmarterValidator.urlify(url, environment=smarter_settings.environment)  # type: ignore[return-value]
        return url

    def _hostname_of(self, attribute: str) -> Optional[str]:
        """
        Return one of the LLMClient's hosts as the hostname of its url in this environment, with its port, or None.

        :param attribute: The name of the host's property, e.g. ``default_host``.
        :returns: The hostname, or None if the LLMClient has no such host, or it isn't valid.
        :rtype: Optional[str]
        """
        try:
            host = getattr(self, attribute)
            if not host:
                return None
            url = SmarterValidator.urlify(host, environment=smarter_settings.environment)
        except SmarterValueError:
            return None
        if not url:
            return None
        hostname = urlparse(url).netloc
        return hostname

    def mode(self, url: str) -> str:
        """
        Determine the mode of the LLMClient based on the provided URL.

        :param url: The URL to evaluate.
        :returns: The mode of the LLMClient (sandbox, custom, default, unknown).
        :rtype: str
        """
        logger.debug("mode: %s", url)
        if not url:
            return self.Modes.UNKNOWN
        SmarterValidator.validate_url(url)
        url = SmarterValidator.urlify(url, environment=smarter_settings.environment)  # type: ignore[return-value]
        parsed_url = urlparse(url)
        input_hostname = parsed_url.netloc

        # most likely case first when running in production, at scale. In local Docker, the
        # llmclient answers at its default url's host, which differs from its default host.
        # The custom domain is the least likely case.
        hosts_by_mode = (
            ("default_host", self.Modes.DEFAULT),
            ("default_url_host", self.Modes.DEFAULT),
            ("sandbox_host", self.Modes.SANDBOX),
            ("custom_host", self.Modes.CUSTOM),
        )
        for attribute, mode in hosts_by_mode:
            hostname = self._hostname_of(attribute)
            if hostname and input_hostname == hostname:
                return mode

        logger.error(
            "Invalid LLMClient url %s received for default_url: %s, sandbox_url: %s, custom_url: %a",
            url,
            self.default_url,
            self.sandbox_url,
            self.custom_url,
        )
        # default to default mode as a safety measure
        return self.Modes.UNKNOWN


__all__ = ["LLMClientUrls"]
