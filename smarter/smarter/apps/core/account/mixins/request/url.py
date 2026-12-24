"""The request's url: its parts, its query string, its host, and whether the request is of interest at all."""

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
Split a host name into its subdomain, domain and suffix, for two diagnostic fields.

The fields are :attr:`SmarterRequestMixin.root_domain` and :attr:`SmarterRequestMixin.subdomain`.

Why this exists: those two properties are the only code that uses tldextract, and the only code
that reads them is :meth:`SmarterRequestMixin.to_json`, the diagnostic dump of what the mixin knows
about a request. Nothing routes, authorizes or finds an LLMClient with them: that is done by the
url patterns above and :attr:`SmarterRequestMixin.api_subdomain`, without tldextract.

Why not ``tldextract.extract()``: telling ``example.co.uk`` from ``co.uk`` takes a list, the Public
Suffix List, and ``tldextract.extract()`` downloads it from publicsuffix.org in each new process
(the pods' disks are read-only and keep no copy). That was an outbound request from every app
pod, for a debug field, to a host the egress proxy doesn't allow (#1085). This extractor uses the
copy of the list that the tldextract package ships, and makes no request.

If the diagnostic fields are ever removed, remove this, and tldextract from the requirements.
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
"""The extensions of the static files that are never an llmclient request."""


class SmarterRequestUrlMixin(SmarterRequestBase):
    """
    Parse the request's url.

    :attr:`qualified_request` screens out the requests that are never an LLMClient's: static files,
    the admin site, the docs, and the cluster's own health checks.
    """

    @cached_property
    def qualified_request(self) -> bool:
        """
        A cursory screening of the WSGI request object to look for any disqualifying conditions that confirm this is not a request that we are interested in.

        The request is considered "qualified" if **all** of the following are true:

        - The request object (``self._smarter_request``) is present.
        - The URL path is present and non-empty.
        - The request does **not** originate from an internal AWS Kubernetes subnet (netloc starts with ``192.168``).
        - The path is **not** in the list of ``amnesty_urls``.
        - The path does **not** start with ``/admin/``.
        - The path does **not** start with ``/docs/``.
        - The path does **not** end with a static file extension (see :data:`STATIC_FILE_EXTENSIONS`).

        Example::

            # True case: a valid llmclient request
            request_mixin = SmarterRequestMixin(request)
            if request_mixin.qualified_request:
                print("This is a qualified llmclient request.")

            # False case: a static asset or admin/docs request
            static_request = SmarterRequestMixin(static_asset_request)
            if not static_request.qualified_request:
                print("This request is not of interest.")

        :returns: True if the request passes all checks and is of interest, otherwise False.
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
        The string representation of the ParseResult object stored in _parsed_url.

        Example::

            request_mixin = SmarterRequestMixin(request)
            url_str = request_mixin.url
            print(url_str)  # e.g., 'https://example.com/path/'

        :returns: The URL as a string.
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
        Expose the private ParseResult URL object as a public property.

        Example::

            request_mixin = SmarterRequestMixin(request)
            parsed = request_mixin.parsed_url
            print(parsed.netloc)  # e.g., 'example.com'

        :returns: The parsed URL, or None if there is no url.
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
        Extract the path parts from the URL.

        Example::

            request_mixin = SmarterRequestMixin(request)
            parts = request_mixin.url_path_parts
            print(parts)  # e.g., ['api', 'v1', 'workbench', '1', 'prompt']

        :returns: A list of strings representing each part of the URL path.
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
        The query string parameters from the Django request object.

        This extracts the query string parameters from the request object and converts them to a dictionary.
        Used in child views to pass optional command-line parameters to the broker.

        Example::

            request_mixin = SmarterRequestMixin(request)
            params = request_mixin.params
            print(params)  # e.g., {'session_key': 'abc123', 'uid': 'xyz'}

        :returns: QueryDict containing the query string parameters.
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
        Unique identifier for the client.

        This is assumed to be a combination of the machine MAC address and the hostname.

        Example::

            request_mixin = SmarterRequestMixin(request)
            uid = request_mixin.uid
            print(uid)  # e.g., '00:1A:2B:3C:4D:5E-myhost'

        :returns: The client UID as a string, or None if not available.
        """
        return self.params.get("uid") if isinstance(self.params, QueryDict) else None

    @cached_property
    def path(self) -> Optional[str]:
        """
        Extract the path from the URL.

        For example, this url returns ``'/llm-client/'``::

            https://hr.3141-5926-5359.alpha.api.example.com/llm-client/

        :returns: The path, ``/`` for an empty path, or None if there is no request or url.
        """
        if not self.smarter_request:
            return None
        if self.parsed_url and self.parsed_url.path == "":
            return "/"
        return self.parsed_url.path if self.parsed_url else None

    @cached_property
    def root_domain(self) -> Optional[str]:
        """
        Extract the root domain from the URL.

        Diagnostic only: :meth:`to_json` reports it, and no other code reads it. See
        :data:`extract_domain`.

        Example::

            request_mixin = SmarterRequestMixin(request)
            print(request_mixin.root_domain)
            # For 'https://hr.3141-5926-5359.alpha.api.example.com/llm-client/' → 'example.com'
            # For 'http://localhost:9357/' → 'localhost'

        :returns: The root domain, or None if not found.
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
        Extract the subdomain from the URL.

        Diagnostic only: :meth:`to_json` reports it, and no other code reads it. To find the
        LLMClient that a url names, use :attr:`api_subdomain`. See :data:`extract_domain`.

        Example::

            request_mixin = SmarterRequestMixin(request)
            sub = request_mixin.subdomain
            print(sub)  # e.g., 'hr.3141-5926-5359.alpha' for
                        # 'https://hr.3141-5926-5359.alpha.api.example.com/llm-client/'

        :returns: The subdomain, or None if not found.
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
        Extract the domain, the host and port, from the URL.

        For example, this url returns ``'hr.3141-5926-5359.alpha.api.example.com'``::

            https://hr.3141-5926-5359.alpha.api.example.com/llm-client/

        :returns: The domain, or None if there is no request or url.
        """
        if not self.smarter_request:
            return None
        if not self.parsed_url:
            return None
        return self.parsed_url.netloc
