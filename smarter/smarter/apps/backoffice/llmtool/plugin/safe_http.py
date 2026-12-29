"""
Safe HTTP requests to user-supplied URLs on the open web.

Plugins such as the SkillPlugin and the WebsearchPlugin make HTTP requests to URLs that
are supplied by manifest authors and, in the case of the WebsearchPlugin, by the LLM
itself. Such requests must not be able to reach the Smarter platform's own network, nor
exhaust its resources. This module provides a single, hardened request function for them.

**Protections:**

- **https only.** Plain http, and every other scheme, is rejected, unless the caller passes
  ``require_https=False``, as an ApiConnection does: its api may be served on plain http.
- **Public addresses only.** The host must resolve, and every address that it resolves to
  must be public. This prevents server-side request forgery (SSRF) against loopback,
  private, link-local (e.g. cloud instance metadata at 169.254.169.254), shared and
  reserved addresses. With ``permit_local_loopback``, loopback hosts are permitted in the
  local environment only (:func:`validate_destination_url`).
- **Connected to the checked address.** The request connects to the address that was checked, with
  the host's name in its ``Host`` header and its TLS handshake, and the host is not resolved again,
  so a DNS answer that changes after the check (DNS rebinding) can't send it elsewhere
  (:func:`send_request`). A request that the environment sends through a proxy, e.g. the platform's
  egress proxy, is sent by name: the proxy refuses private addresses itself.
- **Standard port only.** Only the default https port, 443, is permitted, unless
  ``require_https=False``.
- **No credentials** in URLs.
- **Validated redirects.** Redirects are followed manually, up to a limit, and every hop is
  subject to the same validation, plus an optional caller-supplied policy, e.g. a domain
  allow list. A redirect to another origin drops ``Authorization``, ``Proxy-Authorization``
  and ``Cookie``.
- **Bounded responses.** Responses are streamed, and abandoned once they exceed a size limit.
- **Timeouts** on every request.

.. note::

    **Experimental.** This module was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

import ipaddress
import socket
from dataclasses import dataclass, field
from typing import Callable, Optional
from urllib.parse import urljoin, urlparse

import requests
from pydantic import JsonValue
from requests.adapters import HTTPAdapter

from smarter.common.conf import smarter_settings
from smarter.common.const import SmarterEnvironments
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.typing import SmarterDictType

DEFAULT_TIMEOUT = 15
"""Seconds to wait for each request."""
DEFAULT_MAX_REDIRECTS = 3
"""How many redirects a request follows, unless the caller says otherwise."""

DEFAULT_MAX_BYTES = 2_000_000
"""The default maximum size of a response body, in bytes."""
DEFAULT_USER_AGENT = "Smarter/1.0 (+https://smarter.sh)"
"""The ``User-Agent`` of a request, unless the caller gives one."""

REDIRECT_STATUS_CODES = (301, 302, 303, 307, 308)
"""The HTTP statuses that redirect to another url."""

HTTPS_PORT = 443
"""The port of an https url that names none."""

HTTP_PORT = 80
"""The port of an http url that names none."""

CREDENTIAL_HEADERS = ("authorization", "proxy-authorization", "cookie")
"""
Request headers that are dropped when a redirect leads to another origin, as requests does for.

``Authorization``, so that a server can't redirect a caller's credentials to a host of its choosing.
"""


class SafeHttpError(SmarterValueError):
    """
    Raised when a URL is not permitted, or a request to it fails.

    :ivar status_code: The HTTP status code, if the server responded with an unexpected status.
    """

    def __init__(self, message: str = "", status_code: Optional[int] = None):
        """
        Initialize the exception.

        :param message: What went wrong.
        :param status_code: The HTTP status code, if the server responded with an unexpected one.
        """
        super().__init__(message)
        self.status_code = status_code


@dataclass
class SafeResponse:
    """
    The response to a safe HTTP request.

    :ivar url: The final URL, after any redirects.
    :ivar status_code: The HTTP status code.
    :ivar headers: The response headers, with lower case names.
    :ivar content: The response body.
    :ivar redirects: The URLs that were redirected from, in order.
    """

    url: str
    status_code: int
    headers: dict[str, str]
    content: bytes
    redirects: list[str] = field(default_factory=list)

    @property
    def content_type(self) -> str:
        """Return the media type of the response, without parameters, e.g. ``text/html``."""
        return self.headers.get("content-type", "").split(";", 1)[0].strip().lower()

    @property
    def charset(self) -> Optional[str]:
        """Return the character set declared by the Content-Type header, if any."""
        for parameter in self.headers.get("content-type", "").split(";")[1:]:
            key, _, value = parameter.strip().partition("=")
            if key.lower() == "charset" and value:
                return value.strip("\"'")
        return None

    def json(self) -> JsonValue:
        """
        Return the response body, parsed as JSON.

        :returns: The parsed body.
        :raises ValueError: If the body is not JSON in its declared character set, or in UTF-8.
        """
        encoding = self.charset or "utf-8"
        try:
            text = self.content.decode(encoding)
        except LookupError:
            # a charset that Python doesn't know, e.g. a typo in the server's Content-Type.
            text = self.content.decode("utf-8")
        parsed = json.loads(text)
        return parsed


def is_loopback_host(hostname: Optional[str]) -> bool:
    """
    Return whether a host name is the local machine: ``localhost``, a subdomain of it, or a loopback address.

    The local hosts are those of
    :attr:`SmarterValidator.LOCAL_HOSTS <smarter.lib.django.validators.SmarterValidator.LOCAL_HOSTS>`, any subdomain of
    ``localhost``, e.g. ``api.localhost``, and any loopback address, e.g. ``::1``. The name is not resolved, so this
    tells only what the name says. :func:`validate_public_url` refuses all of them. Callers that permit loopback hosts,
    e.g. the MCPClient in the local environment, use this to decide when to skip it.

    :param hostname: A host name or IP address, without a port, e.g. ``urlparse(url).hostname``.
    :returns: True if the host is the local machine.
    """
    if not hostname:
        return False
    host = hostname.lower().rstrip(".").strip("[]")
    local_hosts = {local_host.rsplit(":", 1)[0] for local_host in SmarterValidator.LOCAL_HOSTS}
    if host in local_hosts or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def validate_public_url(url: str, *, require_https: bool = True) -> None:
    """
    Validate that a URL is https, and that every address its host resolves to is public.

    It must also use the standard port, and have no credentials.

    :param url: The URL to validate.
    :param require_https: False also permits plain http, and any port. The host must still resolve to public addresses
        only. For an ApiConnection, whose api may be served on plain http or on its own port.
    :raises SafeHttpError: If the URL is not permitted.
    """
    hostname, port = permitted_host_and_port(url, require_https=require_https)
    require_public_addresses(hostname, port)


def permitted_host_and_port(url: str, *, require_https: bool = True) -> tuple[str, int]:
    """
    Check a URL's scheme, credentials and port, without resolving its host.

    :param url: The URL.
    :param require_https: False also permits plain http, and any port.
    :returns: The URL's host, and its port, or its scheme's default port.
    :raises SafeHttpError: If the URL is not permitted.
    """
    try:
        parsed = urlparse(url)
        port = parsed.port
    except ValueError as e:
        raise SafeHttpError(f"invalid url: {url}") from e
    if require_https:
        permitted_schemes: tuple[str, ...] = ("https",)
    else:
        permitted_schemes = ("http", "https")
    hostname = parsed.hostname
    if parsed.scheme not in permitted_schemes or not hostname:
        raise SafeHttpError(f"only {' and '.join(permitted_schemes)} urls are permitted: {url}")
    if parsed.username or parsed.password:
        raise SafeHttpError("urls must not contain credentials.")
    if require_https and port not in (None, HTTPS_PORT):
        raise SafeHttpError(f"only the standard https port is permitted: {url}")
    if port is not None:
        return hostname, port
    if parsed.scheme == "https":
        return hostname, HTTPS_PORT
    return hostname, HTTP_PORT


def require_public_addresses(hostname: str, port: int) -> list[str]:
    """
    Resolve a host, and check that every address it resolves to is public.

    :param hostname: The host name.
    :param port: The port that will be connected to.
    :returns: The addresses, every one of them public, in the resolver's order, e.g. ``["93.184.215.14"]``.
    :raises SafeHttpError: If the host can't be resolved, or any of its addresses is not public.
    """
    try:
        records = socket.getaddrinfo(hostname, port, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError) as e:
        raise SafeHttpError(f"host could not be resolved: {hostname}") from e
    if not records:
        raise SafeHttpError(f"host could not be resolved: {hostname}")
    addresses: list[str] = []
    for record in records:
        # each record is (family, type, proto, canonname, sockaddr). For IPv4 and IPv6 the sockaddr starts
        # with the address as a str; typeshed also allows an int.
        host = str(record[4][0])
        # an IPv6 address may end with its zone, e.g. fe80::1%eth0: the zone is not part of the address.
        address = host.split("%", 1)[0]
        ip = ipaddress.ip_address(address)
        if not ip.is_global:
            raise SafeHttpError(f"host must have a public address: {hostname}")
        addresses.append(address)
    return addresses


def validate_destination_url(url: str, *, require_https: bool = True) -> None:
    """
    Validate a URL that Smarter connects to for an account's resource.

    It is, for example, an MCPClient's server or an ApiConnection's api.

    In the local environment, a loopback host, e.g. ``http://localhost:9357/`` or ``https://127.0.0.1/``, is permitted,
    over http or https and on any port, so that a developer's resources can reach services that run on their machine,
    such as the platform's own api. Every other URL, and every URL in every other environment, must pass
    :func:`validate_public_url`. Loopback hosts are never permitted in a deployed environment, where they would let a
    manifest reach the services of the Smarter server itself.

    :param url: The URL.
    :param require_https: Passed to :func:`validate_public_url`.
    :raises SafeHttpError: If the URL is not permitted.
    """
    if smarter_settings.environment == SmarterEnvironments.LOCAL and is_loopback_url(url):
        return
    validate_public_url(url, require_https=require_https)


def is_loopback_url(url: str) -> bool:
    """
    Return whether a URL is http or https, to a loopback host.

    :param url: The URL.
    :returns: True if it is, False otherwise, including when it can't be parsed.
    """
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    return is_loopback_host(parsed.hostname)


def same_origin(first_url: str, second_url: str) -> bool:
    """
    Return whether two URLs have the same scheme, host and port.

    :param first_url: A URL.
    :param second_url: Another URL.
    :returns: True if a request to one could share credentials with the other.
    """
    first = urlparse(first_url)
    second = urlparse(second_url)
    same_scheme = first.scheme == second.scheme
    same_host = (first.hostname or "").lower() == (second.hostname or "").lower()
    same_port = first.port == second.port
    return same_scheme and same_host and same_port


def validate_request_url(url: str, *, require_https: bool, permit_local_loopback: bool) -> Optional[str]:
    """
    Validate a URL that :func:`fetch` is about to request, and return the address to connect to.

    It is the first URL, or a redirect's.

    The request connects to this address, and to no other: see :func:`send_request`. Its host is not resolved again, so
    a host whose DNS answer changes between the check and the connection (DNS rebinding) can't send the request to an
    address that wasn't checked.

    :param url: The URL.
    :param require_https: Passed to :func:`validate_public_url`.
    :param permit_local_loopback: True permits loopback hosts in the local environment, as
        :func:`validate_destination_url` does.
    :returns: The first of the public addresses that the host resolves to, or None for a loopback host in the local
        environment, which is requested by its name.
    :raises SafeHttpError: If the URL is not permitted.
    """
    if permit_local_loopback:
        is_local = smarter_settings.environment == SmarterEnvironments.LOCAL
        if is_local and is_loopback_url(url):
            return None
    hostname, port = permitted_host_and_port(url, require_https=require_https)
    addresses = require_public_addresses(hostname, port)
    return addresses[0]


def redirect_headers(headers: dict[str, str], from_url: str, to_url: str) -> dict[str, str]:
    """
    Return the headers to send to a redirect's URL.

    A redirect within an origin keeps them all. A redirect to another origin drops
    :data:`CREDENTIAL_HEADERS`, in a new dict, so the one that earlier requests were sent with is
    unchanged.

    :param headers: The headers of the request that was redirected.
    :param from_url: The URL that was redirected.
    :param to_url: The redirect's URL.
    :returns: The headers for the redirect's request.
    """
    if same_origin(from_url, to_url):
        return headers
    kept_headers: dict[str, str] = {}
    for name, value in headers.items():
        if name.lower() not in CREDENTIAL_HEADERS:
            kept_headers[name] = value
    return kept_headers


NO_PROXIES: dict[str, Optional[str]] = {"http": None, "https": None, "all": None}
"""
The ``proxies`` of a request that connects to its address directly, whatever the environment's proxy variables say.

requests adds the proxies of the environment (``HTTPS_PROXY``, ``HTTP_PROXY``, ``ALL_PROXY``) only to the schemes
that a request's own ``proxies`` don't name, so naming each scheme with None turns them off.
"""


class PinnedHostAdapter(HTTPAdapter):
    """
    A transport adapter for a request whose url names an IP address, sent on behalf of a host name.

    :func:`send_request` replaces a url's host with the address that it checked, so that the connection
    can only go there. For https, this adapter gives the TLS connection the host's name, as its server
    name (SNI) and as the name that the server's certificate must match, so that the certificate is
    verified for the host, exactly as it is for a request to the host by its name.
    """

    def __init__(self, hostname: str):
        """:param hostname: The host's name, from the url that the caller requested, e.g. ``example.com``."""
        self.hostname = hostname
        super().__init__()

    def build_connection_pool_key_attributes(self, request, verify, cert=None):
        """
        Add the host's name to the parameters of the connection pool that sends an https request.

        :param request: The request.
        :param verify: Whether to verify the server's certificate, or the path of the certificate authorities.
        :param cert: The client's certificate, if any.
        :returns: requests' own parameters, with ``server_hostname`` and ``assert_hostname`` for https.
        """
        host_params, pool_kwargs = super().build_connection_pool_key_attributes(request, verify, cert)
        if host_params["scheme"] == "https":
            # urllib3's connection pools take server_hostname and assert_hostname, but requests' type stubs
            # list only the keys that requests sets itself, so the type checkers are told to allow these two.
            pool_kwargs["server_hostname"] = self.hostname  # type: ignore[typeddict-unknown-key]  # pyright: ignore
            pool_kwargs["assert_hostname"] = self.hostname  # type: ignore[typeddict-unknown-key]  # pyright: ignore
        return host_params, pool_kwargs


def uses_proxy(url: str) -> bool:
    """
    Return whether the environment sends a request for a url through a proxy, e.g. the platform's egress proxy.

    :param url: The url, with its host's name.
    :returns: True if ``HTTPS_PROXY``, ``HTTP_PROXY`` or ``ALL_PROXY`` applies to it, and ``NO_PROXY`` doesn't exempt
        it.
    """
    scheme = urlparse(url).scheme
    proxies = requests.utils.get_environ_proxies(url)
    if proxies.get(scheme):
        return True
    if proxies.get("all"):
        return True
    return False


def pinned_url(url: str, address: str) -> str:
    """
    Return a url with its host replaced by an IP address, keeping its scheme, port, path and query.

    :param url: The url, e.g. ``https://example.com:8443/a?b=1``.
    :param address: The address, e.g. ``93.184.215.14`` or ``2606:2800:21f:cb07:6820:80da:af6b:8b2c``.
    :returns: e.g. ``https://93.184.215.14:8443/a?b=1``. An IPv6 address is written in brackets, as urls require.
    """
    parsed = urlparse(url)
    if ":" in address:
        host = f"[{address}]"
    else:
        host = address
    if parsed.port is not None:
        host = f"{host}:{parsed.port}"
    retval = parsed._replace(netloc=host).geturl()
    return retval


# pylint: disable=too-many-arguments
def send_request(
    method: str,
    url: str,
    *,
    address: Optional[str],
    headers: dict[str, str],
    params: Optional[SmarterDictType],
    json: Optional[JsonValue],
    data: Optional[bytes],
    timeout: float,
    allow_redirects: bool,
    stream: bool,
) -> requests.Response:
    """
    Send one HTTP request, connecting to an address that was checked, and to no other.

    With an address, the request goes to the address, with the url's host in its ``Host`` header and, for
    https, as the TLS server name and the name that the certificate must match (:class:`PinnedHostAdapter`).
    The host is not resolved again, so DNS rebinding can't move the connection to another address.

    Without an address (a loopback host in the local environment), or when the environment sends the url
    through a proxy, the request is sent by the url's host name. The platform's egress proxy refuses
    private, link-local and metadata addresses itself.

    The keyword arguments are those of ``requests.request``. Tests replace this function to serve fake responses.

    :param method: The HTTP method.
    :param url: The url, with its host's name.
    :param address: The address to connect to, from :func:`validate_request_url`, or None.
    :param headers: The request headers.
    :param params: URL query string parameters.
    :param json: A JSON request body.
    :param data: A request body of raw bytes.
    :param timeout: Seconds to wait.
    :param allow_redirects: Whether requests follows redirects. :func:`fetch` passes False.
    :param stream: Whether the body is read as it is iterated.
    :returns: The response.
    :raises requests.exceptions.RequestException: If the request fails.
    """
    request_url = url
    request_headers = dict(headers)
    proxies: Optional[dict[str, Optional[str]]] = None
    with requests.Session() as session:
        if address is not None and not uses_proxy(url):
            parsed = urlparse(url)
            hostname = parsed.hostname or ""
            request_url = pinned_url(url, address)
            # the url's host and port, as the server expects them, e.g. example.com or example.com:8443.
            request_headers["Host"] = parsed.netloc
            session.mount(f"{parsed.scheme}://", PinnedHostAdapter(hostname))
            proxies = NO_PROXIES
        response = session.request(
            method,
            request_url,
            headers=request_headers,
            params=params,
            json=json,
            data=data,
            timeout=timeout,
            allow_redirects=allow_redirects,
            stream=stream,
            # requests reads a scheme's None as "no proxy" (see NO_PROXIES), but its type stubs allow only
            # strings, so the type checkers are told to allow the None values.
            proxies=proxies,  # type: ignore[arg-type]  # pyright: ignore
        )
    return response


# pylint: disable=too-many-arguments
def _get_response(
    method: str,
    url: str,
    address: Optional[str],
    request_headers: dict[str, str],
    params: Optional[SmarterDictType],
    json_body: Optional[JsonValue],
    request_content: Optional[bytes],
    timeout: float,
    max_bytes: int,
    accept_status: tuple[int, ...],
) -> tuple[int, dict[str, str], bytes]:
    """
    Make one HTTP request for :func:`fetch`, without following a redirect.

    :param method: The HTTP method.
    :param url: The URL, which :func:`fetch` has validated.
    :param address: The address that :func:`validate_request_url` checked, which the request connects to.
    :param request_headers: The request headers.
    :param params: URL query string parameters.
    :param json_body: A JSON request body.
    :param request_content: A request body of raw bytes.
    :param timeout: Seconds to wait for the request.
    :param max_bytes: The maximum size of the response body.
    :param accept_status: The HTTP status codes that constitute success.
    :returns: The response's status code, its headers with lower case names, and its body, which
        is empty for a redirect.
    :raises SafeHttpError: If the request fails or times out, the response status is not
        accepted, or the response is too large.
    """
    try:
        response = send_request(
            method,
            url,
            address=address,
            headers=request_headers,
            params=params,
            json=json_body,
            data=request_content,
            timeout=timeout,
            allow_redirects=False,
            stream=True,
        )
    except requests.exceptions.RequestException as e:
        raise SafeHttpError(f"request to {urlparse(url).netloc} failed: {type(e).__name__}") from e
    try:
        response_headers = {str(key).lower(): str(value) for key, value in (response.headers or {}).items()}
        if response.status_code in REDIRECT_STATUS_CODES and response_headers.get("location"):
            return response.status_code, response_headers, b""
        if response.status_code not in accept_status:
            raise SafeHttpError(
                f"{urlparse(url).netloc} responded with HTTP {response.status_code}",
                status_code=response.status_code,
            )
        content = b""
        for chunk in response.iter_content(chunk_size=65536):
            content += chunk
            if len(content) > max_bytes:
                raise SafeHttpError(f"the response from {url} exceeds the maximum size of {max_bytes} bytes.")
        return response.status_code, response_headers, content
    finally:
        response.close()


# pylint: disable=too-many-arguments,too-many-locals
def fetch(
    url: str,
    *,
    method: str = "GET",
    headers: Optional[dict[str, str]] = None,
    params: Optional[SmarterDictType] = None,
    json_body: Optional[JsonValue] = None,
    content: Optional[bytes] = None,
    timeout: float = DEFAULT_TIMEOUT,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    redirect_policy: Optional[Callable[[str], None]] = None,
    accept_status: tuple[int, ...] = (200,),
    require_https: bool = True,
    permit_local_loopback: bool = False,
) -> SafeResponse:
    """
    Make a safe HTTP request.

    Every URL, the first and each redirect's, is checked before it is requested, with
    :func:`validate_public_url`, or :func:`validate_destination_url` when
    ``permit_local_loopback``. A redirect to another origin (scheme, host and port) drops the
    caller's credential headers, :data:`CREDENTIAL_HEADERS`.

    :param url: The https URL to request.
    :param method: The HTTP method.
    :param headers: Additional request headers. A User-Agent is added if absent.
    :param params: URL query string parameters.
    :param json_body: A JSON request body.
    :param content: A request body of raw bytes, sent as it is, instead of ``json_body``, e.g. an LLM
        provider's request, whose ``Content-Type`` header the caller sets.
    :param timeout: Seconds to wait for each request.
    :param max_bytes: The maximum size of the response body.
    :param max_redirects: The maximum number of redirects to follow.
    :param redirect_policy: Called with each redirect URL. It raises to refuse the redirect.
    :param accept_status: The HTTP status codes that constitute success.
    :param require_https: False also permits plain http, and any port, to public addresses.
    :param permit_local_loopback: True permits loopback hosts in the local environment, as
        :func:`validate_destination_url` does.
    :returns: The response.
    :raises SafeHttpError: If a URL is not permitted, a request fails or times out, the
        response status is not accepted, or the response is too large.

    **Example:**

    .. code-block:: python

        response = fetch("https://example.com/", max_bytes=100_000)
        response.content_type  # 'text/html'

    .. note::

        This function is deliberately not cached with ``@cache_results``, and must stay that
        way. Cache the expensive call that is made with it instead, in its caller, keyed on
        the caller's own parameters and with the caller's TTL, e.g.
        ``ImageSearchPlugin.brave_images()``.

        A brief experiment decorated its request with ``@cache_results(timeout=PluginCacheTtl.DEFAULT)``,
        to cache every plugin's remote calls in one place. Because this is the transport that
        every plugin shares, the cache sat beneath each plugin's own, and silently overrode it:

        - a manifest's ``cacheTtl: 0`` no longer disabled caching, and a plugin's longer or
          shorter TTL was masked by the transport's ten minutes;
        - re-applying a remote SkillPlugin served the old skill, instead of retrieving the
          latest version;
        - each hop of a redirect was replayed from the cache, so a redirect loop was no longer
          requested, and detected, as it happened;
        - HEAD requests that validate image urls were answered from the cache, instead of
          confirming that each url is still available.
    """
    request_headers = {"User-Agent": DEFAULT_USER_AGENT, **(headers or {})}

    redirects: list[str] = []
    for _ in range(max_redirects + 1):
        # validated before every request, including each redirect, since a host's addresses can change. The
        # request connects to the address that was checked, without resolving the host again.
        address = validate_request_url(url, require_https=require_https, permit_local_loopback=permit_local_loopback)
        status_code, response_headers, response_content = _get_response(
            method, url, address, request_headers, params, json_body, content, timeout, max_bytes, accept_status
        )
        location = response_headers.get("location")
        if status_code in REDIRECT_STATUS_CODES and location:
            redirects.append(url)
            redirect_url = urljoin(url, location)
            request_headers = redirect_headers(request_headers, url, redirect_url)
            url = redirect_url
            if status_code in (301, 302, 303):
                method = "GET"
                json_body = None
                content = None
            params = None
            if redirect_policy:
                redirect_policy(url)
            continue
        return SafeResponse(
            url=url,
            status_code=status_code,
            headers=response_headers,
            content=response_content,
            redirects=redirects,
        )
    raise SafeHttpError(f"{url} redirected more than {max_redirects} times.")
