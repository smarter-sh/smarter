"""The part of the LLMClient model that builds its urls: where it answers, and its pages and APIs on the platform."""

import warnings
from typing import Optional
from urllib.parse import urljoin, urlparse

from django.conf import settings

from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.shortcuts import reverse
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle.switches import SmarterWaffleSwitches

from .hosts import LLMClientHosts

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])


class LLMClientUrls(LLMClientHosts):
    """The LLMClient's urls, and its mode, which identifies the host that a url belongs to."""

    # pylint: disable=C0115
    class Meta:
        abstract = True

    class Modes:
        """The kinds of hosts at which an LLMClient answers, as :meth:`LLMClientUrls.mode` returns them."""

        SANDBOX = "sandbox"
        """The platform's own host: :attr:`LLMClientHosts.sandbox_host`."""

        CUSTOM = "custom"
        """A host in the LLMClient's custom domain: :attr:`LLMClientHosts.custom_host`."""

        DEFAULT = "default"
        """The LLMClient's host in the platform's API domain: :attr:`LLMClientHosts.default_host`."""

        UNKNOWN = "unknown"
        """Not a host of the LLMClient."""

    class Schemes:
        """The schemes of an LLMClient's urls."""

        HTTP = "http"
        """The scheme in the local environment."""

        HTTPS = "https"
        """The scheme in every other environment."""

    @property
    def default_url(self) -> str:
        """
        The url at which the LLMClient answers once it is deployed, unless it has a custom domain.

        Its host is :attr:`default_url_host`. DNS records, ingresses and certificates use :attr:`default_host` instead,
        which is different in local Docker.

        :returns: The url, e.g. ``https://example.1234-5678-9012.alpha.api.example.com/``.
        """
        url = SmarterValidator.urlify(self.default_url_host, environment=smarter_settings.environment)
        return url  # type: ignore[return-value]

    @property
    def custom_url(self) -> Optional[str]:
        """
        The url of the LLMClient in its custom domain.

        :returns: The url, e.g. ``https://example.example.com/``, or None if there is no :attr:`custom_host`.
        """
        if self.custom_host:
            return SmarterValidator.urlify(self.custom_host, environment=smarter_settings.environment)  # type: ignore[return-value]
        return None

    @property
    def sandbox_url(self) -> str:
        """
        The url of the LLMClient's sandbox on the platform's own host, which is available before it is deployed.

        :returns: The url, e.g. ``https://alpha.platform.example.com/workbench/llm-clients/<hashed_id>/``.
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
        The url of the web console's page that displays the LLMClient's manifest.

        :returns: The url, e.g. ``https://alpha.platform.example.com/workbench/llm-clients/<hashed_id>/manifest/``.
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
        The url of the web console's workbench, in which the LLMClient's developer tests its prompts.

        :returns: The url, e.g. ``https://alpha.platform.example.com/workbench/llm-clients/<hashed_id>/prompt/``.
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
        The url at which the LLMClient currently answers.

        :returns: If the LLMClient is deployed, :attr:`custom_url`, or :attr:`default_url` if it has none. Otherwise,
            :attr:`sandbox_url`.
        """
        if self.deployed:
            return self.custom_url or self.default_url
        return self.sandbox_url

    @property
    def url_llmclient(self) -> str:
        """
        The url of the LLMClient's prompt API on the platform, to which Smarter Chat sends prompts.

        :returns: The url, e.g. ``http://localhost:9357/api/v1/llm-clients/<hashed_id>/prompt/``.
        :raises SmarterValueError: If the url isn't valid.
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
        The url of the LLMClient's configuration API on the platform, which Smarter Chat requests when it starts.

        :returns: The url, e.g. ``http://localhost:9357/api/v1/llm-clients/<hashed_id>/config/``.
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
        The url of the LLMClient's page in the web console's workbench.

        Deprecated: use :attr:`workbench_url`.

        :returns: The same url as :attr:`workbench_url`.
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
        Return one of the LLMClient's hosts in the form in which it appears in a url in this environment.

        :param attribute: The name of the host's property, e.g. ``default_host``.
        :returns: The host, with its port if it has one, or None if the LLMClient has no such host, or it isn't valid.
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
        Return the kind of host that a url belongs to.

        :param url: The url.
        :returns: One of :class:`Modes`. It is ``UNKNOWN`` if the url is empty, or isn't on a host of the LLMClient,
            which is logged as an error.
        :raises SmarterValueError: If the url isn't valid.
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
        # the url is on none of the LLMClient's hosts.
        return self.Modes.UNKNOWN


__all__ = ["LLMClientUrls"]
