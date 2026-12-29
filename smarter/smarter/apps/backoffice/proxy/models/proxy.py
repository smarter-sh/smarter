"""
Proxy: passthrough access to a 3rd party LLM provider's API, with an API key that Smarter keeps.

A Proxy forwards requests, as they are, to an LLM provider's native API, e.g.
``https://api.openai.com/v1/``. The only difference between calling the provider directly
and calling it through a Proxy is the API key: the caller authenticates with a Smarter API
key, and Smarter adds the provider's API key, which it keeps in a
:class:`~smarter.apps.core.secret.models.Secret`. The provider's API key never leaves Smarter.

.. code-block:: text

    client --(Smarter API key)--> /api/v1/proxy/<name>/<path> --(provider API key)--> <base_url><path>

A Proxy is configured by a Proxy manifest. See
:mod:`smarter.apps.backoffice.proxy.manifest.models.proxy.spec`.

A Proxy may also be served on a :class:`~smarter.apps.core.customdomain.models.CustomDomain`, at its custom
host, ``<name>.<domain>``, whose root is the provider's base URL:

.. code-block:: text

    https://openai.llm.example.com/<path> --(provider API key)--> <base_url><path>

Like other Smarter resources, a Proxy is owned by a user, and its visibility is
determined by ownership and role: the built-in Proxies are owned by the Smarter admin,
so every account may use them.
"""

import fnmatch
from typing import Optional
from urllib.parse import urlparse

from django.db import models
from django.urls import NoReverseMatch, reverse

from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.proxy.const import (
    DEFAULT_AUTH_HEADER,
    DEFAULT_AUTH_SCHEME,
    DEFAULT_TIMEOUT,
)
from smarter.apps.core.account.models import (
    MetaDataWithOwnershipModel,
    MetaDataWithOwnershipModelManager,
)
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.secret.models import Secret
from smarter.common.conf import smarter_settings
from smarter.common.utils import rfc1034_compliant_str
from smarter.lib import logging
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROXY_LOGGING])


def normalize_path(path: Optional[str]) -> Optional[str]:
    """
    Normalize a path within a Proxy's base URL, e.g. ``/chat/completions`` to ``chat/completions``.

    The path is relative to the base URL, so its leading slashes are removed. Paths that could leave the base URL are
    refused: ``..`` and ``.`` segments, empty segments, backslashes, and absolute URLs.

    :param path: The path, or None for the base URL itself.
    :returns: The normalized path, or None if it is refused.
    """
    path = (path or "").lstrip("/")
    if not path:
        return ""
    if "\\" in path or "://" in path or "%2e" in path.lower() or "%2f" in path.lower():
        return None
    segments = path.split("/")
    # a trailing slash is allowed, e.g. models/, but no other empty segments.
    if any(segment in ("", ".", "..") for segment in segments[:-1]) or segments[-1] in (".", ".."):
        return None
    return path


class Proxy(MetaDataWithOwnershipModel):
    """
    A Proxy of a 3rd party LLM provider's API.

    :param provider: The Provider whose API the Proxy forwards to.
    :param api_key_secret: The Secret that contains the provider's API key. If ``None``, the
        Provider's own API key Secret is used.
    :param base_url: The base URL of the provider's API. If empty, the Provider's base URL is used.
    :param auth_header: The HTTP header in which the provider expects its API key, e.g.
        ``Authorization`` or ``x-api-key``.
    :param auth_scheme: The prefix of the API key in the header, e.g. ``Bearer``, or empty for none.
    :param headers: Other HTTP headers that are added to every request, e.g.
        ``{"anthropic-version": "2023-06-01"}``.
    :param allowed_paths: The paths, relative to the base URL, that callers may use, as glob
        patterns, e.g. ``["chat/completions", "models/*"]``. Empty allows every path.
    :param timeout: The most seconds to wait for the provider's response.
    :param is_active: Inactive Proxies refuse every request.
    :param journal_bodies: Whether the journal keeps each forwarded request's bodies.
    :param custom_domain: The CustomDomain on which the Proxy is also served, at its
        :attr:`custom_host`, or None. Several Proxies may share one.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name = "Proxy"
        verbose_name_plural = "Proxies"
        constraints = [
            models.UniqueConstraint(fields=["user_profile", "name"], name="proxy_proxy_unique"),
        ]

    objects = MetaDataWithOwnershipModelManager()

    provider = models.ForeignKey(
        Provider,
        on_delete=models.CASCADE,
        related_name="proxies",
        help_text="The provider whose API this proxy forwards requests to.",
    )
    api_key_secret = models.ForeignKey(
        Secret,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="proxies",
        help_text="The secret containing the provider's API key. If empty, the provider's own API key is used.",
    )
    base_url = models.URLField(
        max_length=255,
        blank=True,
        default="",
        help_text="The base URL of the provider's API, e.g. https://api.openai.com/v1/. If empty, the provider's base URL is used.",
    )
    auth_header = models.CharField(
        max_length=64,
        default=DEFAULT_AUTH_HEADER,
        help_text="The HTTP header in which the provider expects its API key, e.g. 'Authorization' or 'x-api-key'.",
    )
    auth_scheme = models.CharField(
        max_length=32,
        blank=True,
        default=DEFAULT_AUTH_SCHEME,
        help_text="The prefix of the API key in the auth header, e.g. 'Bearer'. Empty for none.",
    )
    headers = models.JSONField(
        default=dict,
        blank=True,
        help_text="Other HTTP headers that are added to every request, e.g. {'anthropic-version': '2023-06-01'}.",
    )
    allowed_paths = models.JSONField(
        default=list,
        blank=True,
        help_text="Glob patterns of the paths, relative to the base URL, that callers may use. Empty allows every path.",
    )
    timeout = models.PositiveIntegerField(
        default=DEFAULT_TIMEOUT,
        help_text="The most seconds to wait for the provider's response.",
    )
    is_active = models.BooleanField(default=True, help_text="Inactive proxies refuse every request.")
    journal_bodies = models.BooleanField(
        default=True,
        help_text=(
            "Whether the journal entry of each forwarded request keeps the request's and the response's bodies, "
            "with their credentials redacted. Without them, it keeps the method, path, status and token usage."
        ),
    )
    custom_domain = models.ForeignKey(
        CustomDomain,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="proxies",
        help_text=(
            "The custom domain on which the proxy is also served, at <name>.<domain>, e.g. openai.llm.example.com. "
            "It must belong to the proxy owner's account."
        ),
    )

    def __str__(self) -> str:
        """
        Return the Proxy's name.

        :returns: The name.
        """
        return f"{self.name}"

    @property
    def is_billable_resource(self) -> bool:
        """
        Return whether charges are recorded for the resource: each request is charged to the Proxy, and to the caller.

        :returns: True.
        """
        return True

    @property
    def upstream_base_url(self) -> str:
        """
        Return the base URL of the provider's API: :attr:`base_url`, or else the Provider's.

        :returns: The base URL, with a trailing slash, or an empty string if neither is set.
        """
        url: Optional[str] = self.base_url
        if not url and self.provider_id:  # type: ignore[attr-defined]
            url = self.provider.base_url
        if not url:
            url = ""
        if url and not url.endswith("/"):
            url += "/"
        return url

    @property
    def upstream_host(self) -> str:
        """
        Return the host name of the provider's API.

        :returns: The host, e.g. ``api.openai.com``, or an empty string without a base URL.
        """
        return urlparse(self.upstream_base_url).hostname or ""

    @property
    def secret(self) -> Optional[Secret]:
        """
        Return the Secret that holds the provider's API key: :attr:`api_key_secret`, or else the Provider's.

        :returns: The Secret, or None if neither is set.
        """
        if self.api_key_secret_id:  # type: ignore[attr-defined]
            return self.api_key_secret
        if self.provider_id and self.provider.api_key_id:  # type: ignore[attr-defined]
            return self.provider.api_key
        return None

    def may_use_secret(self, secret: Optional[Secret]) -> bool:
        """
        Return whether the Proxy may send the API key of a Secret, which must belong to its owner's account.

        Otherwise anyone could write a Proxy that sends another account's API key, e.g. the platform's, to a base URL of
        their choosing. The built-in Proxies, which the Smarter admin owns, may use the platform's Secrets, and every
        account may use them.

        :param secret: The Secret, or None.
        :returns: True if the Proxy may use it. False without a Secret.
        """
        if secret is None:
            return False
        return secret.user_profile.account_id == self.user_profile.account_id  # type: ignore[attr-defined]

    @property
    def secret_name(self) -> Optional[str]:
        """
        Return the name of :attr:`secret`, never its value.

        :returns: The name, or None without a Secret.
        """
        secret = self.secret
        return secret.name if secret else None

    def upstream_url(self, path: str) -> Optional[str]:
        """
        Return the provider's URL of a path.

        :param path: The path, relative to the base URL.
        :returns: The URL, or None if :func:`normalize_path` refuses the path.
        """
        normalized = normalize_path(path)
        if normalized is None:
            return None
        return self.upstream_base_url + normalized

    def is_path_allowed(self, path: str) -> bool:
        """
        Return whether callers may use a path: it is valid, and :attr:`allowed_paths` is empty or a pattern matches it.

        The patterns are matched with :func:`fnmatch.fnmatchcase`, so ``*`` also matches ``/``, e.g. ``models/*``
        matches ``models/gemini-2.5-flash:generateContent``. A trailing slash is ignored.

        :param path: The path, relative to the base URL.
        :returns: True if they may use it.
        """
        normalized = normalize_path(path)
        if normalized is None:
            return False
        if not self.allowed_paths:
            return True
        normalized = normalized.rstrip("/")
        patterns = list(self.allowed_paths or [])
        return any(fnmatch.fnmatchcase(normalized, str(pattern).strip("/")) for pattern in patterns)

    def auth_header_value(self, api_key: str) -> str:
        """
        Return the value of :attr:`auth_header`, which contains the API key, so it never belongs in a log entry.

        :param api_key: The provider's API key.
        :returns: The value, e.g. ``Bearer <key>``, or only the key without a scheme.
        """
        return f"{self.auth_scheme} {api_key}" if self.auth_scheme else api_key

    @property
    def url(self) -> str:
        """
        Return the path of the Proxy's passthrough endpoint.

        :returns: The path, e.g. ``/api/v1/proxy/openai/``, or an empty string while the app is disabled.
        """
        # pylint: disable=C0415
        from smarter.apps.backoffice.proxy.api.v1.urls import ProxyApiV1ReverseViews

        try:
            return reverse(
                f"{ProxyApiV1ReverseViews.namespace}:{ProxyApiV1ReverseViews.passthrough_root}",
                kwargs={"name": self.name},
            )
        except NoReverseMatch:
            return ""

    @property
    def custom_host_name(self) -> Optional[str]:
        """
        Return the host of the Proxy on its custom domain, ``<name>.<domain>``, whether or not the domain is verified.

        The name is RFC 1034 compliant, e.g. ``my_proxy`` is ``my-proxy``. Its DNS record, ingress and certificate are
        named after it.

        :returns: The host, e.g. ``openai.llm.example.com``, or None if the Proxy has no custom domain.
        """
        if not self.custom_domain_id:  # type: ignore[attr-defined]
            return None
        if not self.name:
            return None
        # not rfc1034_compliant_name, which is cached: a renamed Proxy has a new host.
        label = rfc1034_compliant_str(self.name)
        host = f"{label}.{self.custom_domain.domain_name}".lower()  # type: ignore[union-attr]
        return host

    @property
    def custom_host(self) -> Optional[str]:
        """
        Return the host at which the Proxy answers on its custom domain, once the domain is verified.

        :returns: The host, e.g. ``openai.llm.example.com``, or None if the Proxy has no verified custom domain.
        :raises SmarterValueError: If the host is not a valid domain name.
        """
        host = self.custom_host_name
        if not host:
            return None
        if not self.custom_domain.is_verified:  # type: ignore[union-attr]
            return None
        SmarterValidator.validate_domain(host)
        return host

    @property
    def custom_url(self) -> Optional[str]:
        """
        Return the Proxy's url on its custom domain, which stands for the provider's base URL.

        :returns: The url, e.g. ``https://openai.llm.example.com/``, or None if the Proxy has no verified custom domain.
        """
        host = self.custom_host
        if not host:
            return None
        url = SmarterValidator.urlify(host, environment=smarter_settings.environment)
        return url

    @property
    def manifest_url(self) -> str:
        """
        Return the url of the Proxy's manifest page in the web console.

        :returns: The url's path.
        """
        # pylint: disable=C0415
        from smarter.apps.backoffice.proxy.urls import ProxyReverseNames

        return reverse(
            f"{ProxyReverseNames.namespace}:{ProxyReverseNames.detailview}",
            kwargs={"hashed_id": self.hashed_id},  # type: ignore[attr-defined]
        )
