"""
The third layer of the request mixin: the request's URL, its parts, and whether it can concern an LLMClient at all.

The later layers decide from the URL which LLMClient a request is for, and they are used by middleware, which runs for
every request. This layer provides the parts of the URL, and :attr:`SmarterRequestUrlMixin.qualified_request` excludes
the requests that never concern an LLMClient, such as those for static files, before any other work is done.

For ``http://example.3141-5926-5359.api.localhost:9357/config/?uid=abc``, the properties are:

.. code-block:: python

    request_mixin.domain          # 'example.3141-5926-5359.api.localhost:9357'
    request_mixin.path            # '/config/'
    request_mixin.url_path_parts  # ['config']
    request_mixin.uid             # 'abc'

``root_domain`` and ``subdomain`` are for diagnostics only. ``extract_domain``, which computes them, makes no network
request.
"""

from functools import cached_property
from typing import Optional
from urllib.parse import ParseResult, urlparse

import tldextract
from django.http import QueryDict

from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.validators import SmarterValidator

from .base import SmarterRequestBase
from .utils import should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)

extract_domain = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None)
"""
Split a host name into its subdomain, domain and suffix, without a request to the internet.

:attr:`SmarterRequestMixin.root_domain` and :attr:`SmarterRequestMixin.subdomain` use it, and only
:meth:`SmarterRequestMixin.to_json`, a diagnostic description of a request, reads those two. Nothing routes, authorizes
or finds an LLMClient with them: the url patterns above and :attr:`SmarterRequestMixin.api_subdomain` do that, without
tldextract.

To tell ``example.co.uk`` from ``co.uk``, tldextract needs the Public Suffix List. ``tldextract.extract()`` downloads
the list from publicsuffix.org in each new process, because the pods' disks are read-only and keep no copy, and the
egress proxy doesn't allow that host (#1085). This extractor reads the copy of the list that the tldextract package
includes.

If the two diagnostic properties are removed, remove this extractor too, and tldextract from the requirements.
"""

STATIC_FILE_EXTENSIONS = (
    ".css",
    ".js",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".ico",
)
"""The extensions of static files.

A request for a path that ends in one of them is never an LLMClient request.
"""


class SmarterRequestUrlMixin(SmarterRequestBase):
    """
    The URL of a request, and its parts.

    It is the third layer of :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin`, and isn't
    instantiated on its own. The next layer,
    :class:`~smarter.apps.core.account.mixins.request.routes.SmarterRequestRoutesMixin`, recognizes the LLMClient URLs
    from these properties.

    - :attr:`qualified_request` excludes the requests that are never an LLMClient's: static files, the admin site, the
      docs, and the cluster's own health checks. Check it first.
    - :attr:`url`, :attr:`parsed_url`, :attr:`domain`, :attr:`path` and :attr:`url_path_parts` are the parts of the URL.
      Each is None or empty if there is no request.
    - :attr:`params` is the query string, and :attr:`uid` the client's id in it.
    """

    @cached_property
    def qualified_request(self) -> bool:
        """
        Return whether the request can concern an LLMClient at all.

        It is a first, inexpensive check, which the properties of the later layers make before they examine the URL. The
        request qualifies if **all** of the following are true:

        - There is a request, and its URL has a path.
        - The host doesn't start with ``192.168``, the internal subnet of the AWS Kubernetes cluster, from which health
          checks come.
        - The path is not in ``amnesty_urls``.
        - The path is not under ``/admin/`` or ``/docs/``.
        - The path does not end with the extension of a static file (:data:`STATIC_FILE_EXTENSIONS`).

        :returns: True if the request qualifies.
        """
        if not self._smarter_request:
            return False
        parsed_url = self.parsed_url
        path = parsed_url.path if parsed_url else None
        if not path:
            return False

        if parsed_url and parsed_url.netloc.startswith("192.168"):
            # internal processes running in a AWS kubernetes internal subnet.
            # definitely not an llmclient request.
            return False

        if path in self.amnesty_urls:
            # amnesty urls are not llmclient requests.
            return False

        if self.url_path_parts and self.url_path_parts[0] in ("admin", "docs"):
            return False

        if isinstance(path, str) and path.replace("/", "").endswith(STATIC_FILE_EXTENSIONS):
            # static asset requests are not llmclient requests.
            return False

        return True

    @property
    def url(self) -> Optional[str]:
        """
        Return the request's absolute URL, its query string included.

        :returns: The URL, or None if there is no request, or the URL is invalid.
        """
        if not self.smarter_request:
            return None
        if self._url:
            if isinstance(self._url, ParseResult):
                return self._url.geturl()
            try:
                url = SmarterValidator.urlify(self._url)
                parsed = urlparse(url)
                base_url = parsed._replace(query="", fragment="").geturl()
                if isinstance(base_url, ParseResult):
                    raise SmarterValueError("Unexpected ParseResult type for base_url.")
                return base_url
            except SmarterValueError as e:
                logger.error(
                    "property encountered an error while validating URL: %s",
                    e,
                )
                return None

        logger.warning(
            "property was accessed before it was initialized. request: %s",
            self.smarter_request,
        )
        return None

    @property
    def parsed_url(self) -> Optional[ParseResult]:
        """
        Return the request's URL as a :class:`~urllib.parse.ParseResult`.

        :returns: The parsed URL, or None if there is no URL.
        """
        if self._parsed_url is None:
            if isinstance(self._url, ParseResult) and self.smarter_request:
                # already parsed by the smarter_request setter, or by a subclass.
                self._parsed_url = self._url
            else:
                url = self.url
                self._parsed_url = urlparse(url) if isinstance(url, str) else None
        return self._parsed_url

    @cached_property
    def url_path_parts(self) -> list[str]:
        """
        Return the segments of the URL's path.

        For example, the path ``/api/v1/llm-clients/1/prompt/`` returns ``['api', 'v1', 'llm-clients', '1', 'prompt']``.

        :returns: The segments. The path ``/`` has one empty segment, ``['']``. The list is empty if there is no URL.
        """
        if not self.parsed_url:
            return []
        path = self.parsed_url.path
        if isinstance(path, bytes):
            path = path.decode("utf-8")
        return path.strip("/").split("/")

    @cached_property
    def params(self) -> QueryDict:
        """
        Return the parameters of the request's query string.

        The CLI's views pass them to the broker as the options of the command.

        :returns: The parameters, or an empty ``QueryDict`` if there is no request or no query string.
        """
        if not self.smarter_request:
            logger.warning(
                "request is None or not set. Cannot extract query string parameters.",
            )
            return QueryDict("")
        if not hasattr(self.smarter_request, "META"):
            logger.warning(
                "request does not have META attribute. Cannot extract query string parameters.",
            )
            return QueryDict("")
        if self.smarter_request.META is None:
            logger.warning(
                "request.META is None. Cannot extract query string parameters.",
            )
            return QueryDict("")
        # Always construct QueryDict, even if QUERY_STRING is empty
        query_string = self.smarter_request.META.get("QUERY_STRING", "")
        if not self._params:
            try:
                self._params = QueryDict(query_string)  # type: ignore
                if not self._params:
                    raise AttributeError("No query string parameters found.")
            except AttributeError:
                return QueryDict("")
        return self._params

    @property
    def uid(self) -> Optional[str]:
        """
        Return the id with which the client identifies itself, the ``uid`` parameter of the query string.

        The CLI is expected to combine the machine's MAC address and host name, e.g. ``00:1A:2B:3C:4D:5E-myhost``. The
        value is not verified.

        :returns: The client's id, or None if the request has none.
        """
        return self.params.get("uid") if isinstance(self.params, QueryDict) else None

    @cached_property
    def path(self) -> Optional[str]:
        """
        Return the path of the URL.

        For example, this URL returns ``'/config/'``::

            https://hr.3141-5926-5359.alpha.api.example.com/config/

        :returns: The path, ``/`` for an empty path, or None if there is no request or URL.
        """
        if not self.smarter_request:
            return None
        if self.parsed_url and self.parsed_url.path == "":
            return "/"
        return self.parsed_url.path if self.parsed_url else None

    @cached_property
    def root_domain(self) -> Optional[str]:
        """
        Return the registered domain of the URL's host, for diagnostics.

        Only ``to_json()`` reads it. See :data:`extract_domain`.

        For example, ``https://hr.3141-5926-5359.alpha.api.example.com/`` returns ``example.com``, and
        ``http://localhost:9357/`` returns ``localhost``.

        :returns: The domain, or None if there is no request or the URL has no domain.
        """
        if not self.smarter_request:
            return None
        if not self.url:
            return None
        url = SmarterValidator.urlify(self.url, environment=smarter_settings.environment)  # type: ignore
        if url:
            extracted = extract_domain(url)
            if extracted.domain and extracted.suffix:
                return f"{extracted.domain}.{extracted.suffix}"
            if extracted.domain:
                return extracted.domain
        logger.warning("failed to extract root domain from url: %s", self.url)
        return None

    @cached_property
    def subdomain(self) -> Optional[str]:
        """
        Return the part of the URL's host before the registered domain, for diagnostics.

        Only ``to_json()`` reads it. To find the LLMClient that a URL names, use ``api_subdomain``. See
        :data:`extract_domain`.

        For example, ``https://hr.3141-5926-5359.alpha.api.example.com/`` returns ``hr.3141-5926-5359.alpha.api``.

        :returns: The subdomain, or None if there is no request or the host has none.
        """
        if not self.smarter_request:
            return None
        if not self.url:
            return None
        extracted = extract_domain(self.url)
        return extracted.subdomain or None

    @cached_property
    def domain(self) -> Optional[str]:
        """
        Return the host and port of the URL.

        For example, this URL returns ``'hr.3141-5926-5359.alpha.api.example.com'``::

            https://hr.3141-5926-5359.alpha.api.example.com/config/

        :returns: The host, with the port if the URL has one, or None if there is no request or URL.
        """
        if not self.smarter_request:
            return None
        if not self.parsed_url:
            return None
        return self.parsed_url.netloc
