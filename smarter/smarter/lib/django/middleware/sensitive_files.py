"""
Middleware that rejects requests for sensitive files, and throttles the clients that send them.

Vulnerability scanners request paths such as ``/.env``, ``/.git/config`` and ``/wp-login.php`` in search of credentials,
backups and known vulnerabilities. :class:`SmarterBlockSensitiveFilesMiddleware` responds to them with the platform's
standard ``404 Not Found`` page, so that a client can't determine that the path was blocked.

**Detection.** The path is first normalized (:meth:`~SmarterBlockSensitiveFilesMiddleware.normalize_path`), which
prevents evasion by double URL encoding, Unicode variants, null bytes or path traversal. The entire path and each of its
segments are then compared with :data:`SENSITIVE_FILES`, which contains exact names and glob patterns. Paths that match
``SENSITIVE_FILES_AMNESTY_PATTERNS``, such as those under ``/static/``, are exempt.

**Throttling.** Each request for a sensitive path is counted, for the client's IP address and for its network, i.e. the
/24 network of an IPv4 address or the /64 network of an IPv6 address:

- After :attr:`~SmarterBlockSensitiveFilesMiddleware.THROTTLE_LIMIT` requests from an address, or
  :attr:`~SmarterBlockSensitiveFilesMiddleware.NETWORK_THROTTLE_LIMIT` requests from a network, the response is
  ``429 Too Many Requests`` for :attr:`~SmarterBlockSensitiveFilesMiddleware.THROTTLE_TIMEOUT` seconds.
- If an address is throttled :attr:`~SmarterBlockSensitiveFilesMiddleware.STRIKE_LIMIT` times within
  :attr:`~SmarterBlockSensitiveFilesMiddleware.STRIKE_WINDOW` seconds, it remains throttled for
  :attr:`~SmarterBlockSensitiveFilesMiddleware.HOLD_TIMEOUT` seconds, since scanners often return after several hours.

Throttling affects only requests for sensitive paths. All other requests are processed normally, because many users can
share one public IP address, e.g. in a university or company network.

**Cache keys.** The counters are stored in the cache with the following keys:

.. code-block:: text

   sensitive_files_throttle:<client_ip>         the number of requests from the client
   sensitive_files_network_throttle:<network>   the number of requests from the network
   sensitive_files_strikes:<client_ip>          the number of times that the client was throttled
   sensitive_files_hold:<client_ip>             exists while the extended throttle is active

**Unknown hosts.** Requests for hosts that Smarter doesn't serve are rejected by
:class:`~smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware` before they reach this
middleware. That middleware calls :meth:`~SmarterBlockSensitiveFilesMiddleware.throttle_rejected_request`, so that they
are also counted.

**Logging.** Log messages contain the path, but not the client's IP address, which is personal data. Non-printable
characters in the path are escaped (:func:`loggable_path`), so that a request can't create forged log entries.

**Ingress.** On AWS, the ingress controller already rejects the most common paths with ``403`` on the platform, API and
chatbot hosts (``aws/terraform/smarter/edge-probe-paths.tf`` in smarter-infrastructure). This middleware contains the
complete list, and also applies to hosts that those rules don't include, such as custom domains. The ingress controller
logs such requests with the client address for 14 days (``aws/terraform/kubernetes_ingress/ingress_log.tf``).

The middleware is enabled by the ``ENABLE_MIDDLEWARE_SENSITIVE_FILES`` waffle switch, and supports both sync and async
mode.
"""

from __future__ import annotations

import fnmatch
import posixpath
import re
import unicodedata
import urllib.parse
from collections.abc import Awaitable, Callable, Iterable
from functools import cached_property, lru_cache
from typing import cast

from asgiref.sync import sync_to_async
from cache_results import lazy_cache as cache
from django.core.handlers.exception import response_for_exception
from django.http import (
    Http404,
    HttpRequest,
    HttpResponse,
    HttpResponseBase,
)

from smarter.common.conf import smarter_settings
from smarter.common.conf.const import SENSITIVE_FILES_AMNESTY_PATTERNS
from smarter.common.mixins import SmarterHelperMixin, SmarterMiddlewareMixin
from smarter.common.utils.networks import network_of
from smarter.lib import logging
from smarter.lib.cache.exceptions import CACHE_EXCEPTIONS
from smarter.lib.django import waffle

GetResponseCallable = Callable[[HttpRequest], HttpResponse]
AsyncGetResponseCallable = Callable[[HttpRequest], Awaitable[HttpResponse]]

logger = logging.getSmarterLogger(__name__, any_switches=[waffle.SmarterWaffleSwitches.MIDDLEWARE_LOGGING])

if waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_SENSITIVE_FILES):
    logger.debug(
        "is %s",
        SmarterHelperMixin().formatted_state_ready,
    )
else:
    logger.debug(
        "is %s. Enable with Django waffle in the admin console.",
        SmarterHelperMixin().formatted_state_not_ready,
    )


ALLOWED_PATTERNS = SENSITIVE_FILES_AMNESTY_PATTERNS
"""The exempt paths, from :data:`smarter.common.conf.const.SENSITIVE_FILES_AMNESTY_PATTERNS`."""

SENSITIVE_FILES = frozenset(
    {
        ".env",
        "config.php",
        "wp-config.php",
        "settings.py",
        ".bak",
        "backup.sql",
        ".tmp",
        ".swp",
        ".git",
        ".svn",
        ".vscode",
        ".ds_store",
        "id_rsa",
        "id_dsa",
        "login.action",
        "info.php",
        "phpinfo.php",
        "php.ini",
        "phpmyadmin",
        "pma",
        "mysql",
        "db",
        "database",
        "backup",
        "dump",
        "sql",
        "sqlite",
        "mssql",
        "oracle",
        "postgres",
        "postgresql",
        "db.sqlite",
        "db.sqlite3",
        "db.mssql",
        "db.oracle",
        "db.postgres",
        "db.postgresql",
        "db.mysql",
        "db.sql",
        "composer.json",
        "composer.lock",
        "package.json",
        "package-lock.json",
        "yarn.lock",
        "gemfile",
        "gemfile.lock",
        "pipfile",
        "pipfile.lock",
        "requirements.txt",
        "credentials.json",
        "secrets.json",
        ".aws",
        ".ssh",
        ".npmrc",
        # machine logins, PyPI's upload tokens and Cloudflare Wrangler's local secrets (issue #1311).
        ".netrc",
        ".pypirc",
        ".dev.vars",
        ".docker",
        "kubeconfig",
        "*.pem",
        "*.key",
        "*.crt",
        "*.cer",
        "*.p12",
        "*.pfx",
        "*.jks",
        "*.keystore",
        "*.env.local",
        "*.env.development",
        "*.env.production",
        "*.env.test",
        "*.env.qa",
        "*.env.staging",
        "*.env.*",
        "*.bak",
        "*.tmp",
        "*.swp",
        "*.log",
        "*.pid",
        "*.sock",
        "*.pid.lock",
        "*.pidfile",
        ".git/config",
        ".aws/credentials",
        ".docker/config.json",
        "ecp/current/exporttool/microsoft.exchange.ediscovery.exporttool.application",
        # Smarter serves no PHP, WordPress or Laravel: every request for one is a scanner's.
        "*.php",
        "wp-admin",
        "wp-content",
        "wp-includes",
        "wp-json",
        "livewire",
        "sanctum",
        "telescope",
        "_ignition",
        # nor other stacks' scripts.
        "cgi-bin",
        "*.cgi",
        "*.jsp",
        "*.asp",
        "*.aspx",
        "*.esp",
        # VPN and firewall appliances' login pages: GlobalProtect, Cisco ASA, Pulse Secure, Citrix,
        # Fortinet, SonicWall, Sophos.
        "global-protect",
        "+cscoe+",
        "dana-na",
        "logonpoint",
        "sslvpn",
        "userportal",
        "remote/login",
        "vpn/index.html",
        # database dumps and archives left on a server, e.g. /dump.sql, /backup.tar.gz. The platform
        # serves none: its data exports are presigned object-storage urls (issue #1307).
        "*.sql",
        "*.sql.gz",
        "*.zip",
        "*.tar",
        "*.tar.gz",
        "*.tgz",
        "*.rar",
        "*.7z",
        # editors' backup copies, e.g. /wp-config.php~.
        "*~",
        # dotfiles that hold credentials: shell history, git's stored passwords, gcloud's keys, and a
        # repository's .github folder.
        ".*_history",
        ".git-credentials",
        ".github",
        ".config",
        "application_default_credentials.json",
        # Spring Boot's actuator, whose heapdump holds a process's memory.
        "actuator",
        "heapdump",
        # copies of .env, e.g. /.env1, /.env_copy, and admins' backup copies, e.g. /phpinfo.php.old
        # (issue #1314).
        ".env*",
        "*.old",
        "*.save",
        "*.orig",
        # package managers' folders: Composer's registry tokens (auth.json), and installed npm packages.
        ".composer",
        "node_modules",
        # copies of wp-config.php under another name, e.g. /wp-config.txt, which a web server sends as plain text.
        "wp-config.*",
        # Vite's build folder, whose manifest lists a single-page app's bundles. The web console's own build is under
        # /static/, which the amnesty patterns exempt.
        ".vite",
        # Apache's status and info pages (mod_status, mod_info), and kubectl's configuration folder, whose config file
        # holds a cluster's credentials (issue #1364).
        "server-status",
        "server-info",
        ".kube",
    }
)
"""
The names and glob patterns of the files and paths that vulnerability scanners request.

They belong to software that the platform doesn't run, such as WordPress, or to files that must never be served, such as
credentials, backups and version control data. No legitimate client requests them.
"""

EXACT_MATCHES = frozenset(pattern for pattern in SENSITIVE_FILES if "*" not in pattern)
"""The entries of :data:`SENSITIVE_FILES` without a wildcard, for a fast lookup."""

GLOB_MATCHES = frozenset(pattern for pattern in SENSITIVE_FILES if "*" in pattern)
"""The entries of :data:`SENSITIVE_FILES` with a wildcard, e.g. ``*.sql``."""

GLOB_REGEX = re.compile("|".join(fnmatch.translate(pattern) for pattern in sorted(GLOB_MATCHES)))
"""A regular expression that matches any of the patterns in :data:`GLOB_MATCHES`."""

SENSITIVE_PATH_CACHE_SIZE = 4096
"""The number of paths for which each process caches the result of :func:`is_sensitive_path`."""

REPEATED_SLASHES = re.compile(r"/+")
"""Matches one or more consecutive slashes."""


class SmarterBlockSensitiveFilesMiddleware(SmarterMiddlewareMixin):
    """
    Respond with ``404`` to requests for sensitive files, and with ``429`` to clients that repeat them.

    Only requests for sensitive files are affected. All other requests of the same client are processed normally,
    because many users can share one IP address. The middleware is enabled by the ``ENABLE_MIDDLEWARE_SENSITIVE_FILES``
    waffle switch. :mod:`smarter.lib.django.middleware.sensitive_files` describes the detection and the limits in
    detail.
    """

    THROTTLE_LIMIT = 5
    """The number of requests for sensitive files after which an IP address is throttled."""

    THROTTLE_TIMEOUT = 600
    """The duration of the throttle, in seconds."""

    NETWORK_THROTTLE_LIMIT = 10
    """
    The number of requests for sensitive files after which a network is throttled.

    It prevents a scanner from avoiding the limit by using many addresses of one network.
    """

    STRIKE_LIMIT = 2
    """The number of times that an address can be throttled before the throttle is extended."""

    STRIKE_WINDOW = 86400
    """The period, in seconds, in which the throttles of an address are counted."""

    HOLD_TIMEOUT = 86400
    """The duration of the extended throttle, in seconds."""

    def __init__(self, get_response: GetResponseCallable | AsyncGetResponseCallable) -> None:
        """
        Initialize the middleware, with :data:`ALLOWED_PATTERNS` as the paths that are never blocked.

        :param get_response: The next middleware or the view.
        """
        super().__init__(get_response)

        self.allowed_patterns = ALLOWED_PATTERNS

    def __call__(self, request: HttpRequest) -> HttpResponseBase | Awaitable[HttpResponseBase]:
        """
        Process a request in sync mode, or delegate to :meth:`__acall__` in async mode.

        Requests aren't inspected if the path is exempt from middleware, e.g. a health check, or if the switch is
        inactive.

        :param request: The HTTP request.
        :returns: ``404`` for a sensitive path, or ``429`` if the client is throttled. Otherwise the response of the
            next middleware or the view, or a coroutine in async mode.
        """
        if self.async_mode:
            return self.__acall__(request)

        if self.deserves_amnesty(request.path):
            return super().__call__(request)

        if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_SENSITIVE_FILES):
            return super().__call__(request)

        response = self._inspect_request(request)

        if response is not None:
            return response

        return super().__call__(request)

    async def __acall__(self, request: HttpRequest) -> HttpResponseBase:
        """
        Process a request in async mode.

        The path is inspected in a thread, since the cache is accessed synchronously.

        :param request: The HTTP request.
        :returns: ``404`` for a sensitive path, or ``429`` if the client is throttled. Otherwise the response of the
            next middleware or the view.
        """
        if self.deserves_amnesty(request.path):
            return await super().__acall__(request)

        if not await waffle.async_switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_SENSITIVE_FILES):
            return await super().__acall__(request)

        response = await sync_to_async(self._inspect_request)(request)

        if response is not None:
            return response

        get_response = cast(AsyncGetResponseCallable, self.get_response)
        return await get_response(request)

    @cached_property
    def formatted_class_name(self) -> str:
        """The formatted name of the class for log messages, including the id of the instance."""
        class_name = f"{__name__}.{self.__class__.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    def _inspect_request(
        self,
        request: HttpRequest,
    ) -> HttpResponse | None:
        """
        Determine whether a request must be rejected, and count it if its path is sensitive.

        The cache is accessed only for sensitive paths.

        :param request: The HTTP request.
        :returns: ``404`` for a sensitive path, ``429`` if the client is throttled, or None if the request is permitted.
        """
        normalized_path = self.normalize_path(request.path)

        if self.is_amnesty_path(normalized_path):
            return None

        if not self.is_sensitive_request(normalized_path):
            return None

        # a scanner wrote the path: escape its newlines before logging it (issue #1327).
        logged_path = loggable_path(normalized_path)

        client_ip = self.get_client_ip(request)

        if not client_ip:
            logger.warning(
                "could not determine client IP for request: %s",
                logged_path,
            )
            return None

        retry_after = self.throttle_timeout(client_ip)
        if retry_after is not None:
            return self.throttled_response(normalized_path, retry_after)

        logger.warning(
            "blocked sensitive request: %s",
            logged_path,
        )

        self.increment_throttle(client_ip)

        # the platform's ordinary 404, so that a blocked path looks like any missing one.
        return response_for_exception(request, Http404())

    def throttle_rejected_request(self, request: HttpRequest) -> HttpResponse | None:
        """
        Count a request for a sensitive path on a host that Smarter doesn't serve.

        Scanners find the host names of LLMClients in certificate transparency logs, and request sensitive paths from
        them. :class:`~smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware`, which precedes
        this middleware, rejects a request for an unknown host with ``400``, and calls this method. These requests
        increment the same counters as other requests for sensitive paths.

        :param request: The rejected request.
        :returns: ``429`` if the path is sensitive and the client is throttled, otherwise None.
        """
        if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_SENSITIVE_FILES):
            return None

        normalized_path = self.normalize_path(request.path)

        if self.is_amnesty_path(normalized_path):
            return None

        if not self.is_sensitive_request(normalized_path):
            return None

        client_ip = self.get_client_ip(request)

        if not client_ip:
            return None

        retry_after = self.throttle_timeout(client_ip)
        if retry_after is not None:
            return self.throttled_response(normalized_path, retry_after)

        self.increment_throttle(client_ip)
        return None

    def throttled_response(self, normalized_path: str, retry_after: int) -> HttpResponse:
        """
        Log a throttled request, and return the ``429`` response.

        :param normalized_path: The normalized path, for the log message.
        :param retry_after: The value of the ``Retry-After`` header, in seconds.
        :returns: The response.
        """
        # a scanner wrote the path: escape its newlines before logging it (issue #1327).
        logged_path = loggable_path(normalized_path)

        # the client's IP address is personal data: log the path, never the address.
        logger.warning(
            "throttled request: %s",
            logged_path,
        )

        throttled = HttpResponse(
            "Too many suspicious requests detected. "
            f"Contact {smarter_settings.platform_branding_support_email} for assistance.",
            status=429,
            content_type="text/plain",
        )
        throttled["Retry-After"] = str(retry_after)
        return throttled

    @staticmethod
    def normalize_path(path: str) -> str:
        """
        Normalize the path of a request, so that encoded variants of a sensitive path are detected.

        The path is URL-decoded twice and normalized to the Unicode form NFKC. Backslashes are replaced with slashes,
        null bytes are removed, repeated slashes are collapsed, ``.`` and ``..`` segments are resolved, and the result
        is converted to lower case.

        :param path: The path of the request.
        :returns: The normalized path, which always starts with ``/``.
        """

        for _ in range(2):
            path = urllib.parse.unquote(path)

        path = unicodedata.normalize("NFKC", path)

        path = path.replace("\\", "/")
        path = path.replace("\x00", "")

        path = REPEATED_SLASHES.sub("/", path)

        path = posixpath.normpath(path)

        if not path.startswith("/"):
            path = f"/{path}"

        return path.lower()

    def is_amnesty_path(self, path: str) -> bool:
        """
        Return whether a path is exempt from inspection.

        :param path: The normalized path.
        :returns: True if the path is one of the amnesty URLs, or the path or one of its segments matches an allowed
            pattern.
        """
        if path.replace("/", "") in self.amnesty_urls:
            return True

        if not self.allowed_patterns:
            return False

        if any(pattern.match(path) for pattern in self.allowed_patterns):
            return True

        for segment in self.iter_path_segments(path):
            for pattern in self.allowed_patterns:
                if pattern.match(segment):
                    return True
        return False

    def is_throttled(self, client_ip: str) -> bool:
        """
        Return whether a client is throttled.

        :param client_ip: The IP address of the client.
        :returns: True if :meth:`throttle_timeout` returns a timeout.
        """
        retry_after = self.throttle_timeout(client_ip)
        is_throttled = retry_after is not None
        return is_throttled

    def throttle_timeout(self, client_ip: str) -> int | None:
        """
        Return the throttle timeout of a client.

        All counters are read in a single cache request. If the cache is unavailable, a warning is logged, and the
        client isn't throttled.

        :param client_ip: The IP address of the client.
        :returns: ``HOLD_TIMEOUT`` if the extended throttle is active, ``THROTTLE_TIMEOUT`` if the client or its network
            has reached its limit, or None if the client isn't throttled.
        """
        throttle_key = self.get_throttle_key(client_ip)
        network_key = self.get_network_throttle_key(client_ip)
        hold_key = self.get_hold_key(client_ip)

        try:
            values = cache.get_many([throttle_key, network_key, hold_key])
        except CACHE_EXCEPTIONS as e:
            # one line, no traceback: Redis being away is an outage to report, not a bug to debug.
            logger.warning("the cache failed, not throttling the request: %s", e)
            return None

        if hold_key in values:
            return self.HOLD_TIMEOUT

        blocked_count = values.get(throttle_key, 0)
        if blocked_count >= self.THROTTLE_LIMIT:
            return self.THROTTLE_TIMEOUT

        network_count = values.get(network_key, 0)
        if network_count >= self.NETWORK_THROTTLE_LIMIT:
            return self.THROTTLE_TIMEOUT

        return None

    def increment_throttle(self, client_ip: str) -> None:
        """
        Increment the counters of a client and its network.

        When the client's counter reaches ``THROTTLE_LIMIT``, a strike is recorded (:meth:`add_strike`). Strikes aren't
        recorded for networks. If the cache is unavailable, a warning is logged, and the request isn't counted.

        :param client_ip: The IP address of the client.
        """
        throttle_key = self.get_throttle_key(client_ip)
        network_key = self.get_network_throttle_key(client_ip)

        try:
            blocked_count = self.count_probe(throttle_key)
            if blocked_count == self.THROTTLE_LIMIT:
                self.add_strike(client_ip)

            network_count = self.count_probe(network_key)
            if network_count == self.NETWORK_THROTTLE_LIMIT:
                # the network is part of the client's address: log the count, never the network.
                logger.warning("throttling a network after %s probes from its addresses", network_count)
        except CACHE_EXCEPTIONS as e:
            # one line, no traceback: Redis being away is an outage to report, not a bug to debug.
            logger.warning("the cache failed, not counting the probe: %s", e)

    def count_probe(self, key: str) -> int:
        """
        Increment a counter, and reset its expiration to ``THROTTLE_TIMEOUT``.

        The caller must handle cache errors.

        :param key: The cache key of the counter.
        :returns: The new value.
        """
        try:
            count = cache.incr(key)
        except ValueError:
            # the key doesn't exist: this is the first probe.
            count = 1
        cache.set(key, count, timeout=self.THROTTLE_TIMEOUT)
        return count

    def add_strike(self, client_ip: str) -> None:
        """
        Record that a client was throttled, and activate the extended throttle when ``STRIKE_LIMIT`` is reached.

        Strikes expire ``STRIKE_WINDOW`` seconds after the first one. The caller must handle cache errors.

        :param client_ip: The IP address of the client.
        """
        strikes_key = self.get_strikes_key(client_ip)

        # add() sets the key only if it is missing, so the window runs from the first strike.
        cache.add(strikes_key, 0, timeout=self.STRIKE_WINDOW)
        strikes = cache.incr(strikes_key)

        if strikes < self.STRIKE_LIMIT:
            return

        hold_key = self.get_hold_key(client_ip)
        cache.set(hold_key, strikes, timeout=self.HOLD_TIMEOUT)

        # the client's IP address is personal data: log the counts, never the address.
        logger.warning(
            "holding a client throttled %s times within %s seconds, for %s seconds",
            strikes,
            self.STRIKE_WINDOW,
            self.HOLD_TIMEOUT,
        )

    @staticmethod
    def get_throttle_key(client_ip: str) -> str:
        """
        Return the cache key of the request counter of a client.

        :param client_ip: The IP address of the client.
        :returns: The cache key.
        """
        return f"sensitive_files_throttle:{client_ip}"

    @staticmethod
    def get_network_throttle_key(client_ip: str) -> str:
        """
        Return the cache key of the request counter of a client's network.

        :param client_ip: The IP address of the client.
        :returns: The cache key, which contains the /24 network of an IPv4 address or the /64 network of an IPv6
            address.
        """
        network = network_of(client_ip)
        return f"sensitive_files_network_throttle:{network}"

    @staticmethod
    def get_strikes_key(client_ip: str) -> str:
        """
        Return the cache key of the strike counter of a client.

        :param client_ip: The IP address of the client.
        :returns: The cache key.
        """
        return f"sensitive_files_strikes:{client_ip}"

    @staticmethod
    def get_hold_key(client_ip: str) -> str:
        """
        Return the cache key that exists while the extended throttle of a client is active.

        :param client_ip: The IP address of the client.
        :returns: The cache key.
        """
        return f"sensitive_files_hold:{client_ip}"

    @staticmethod
    def iter_path_segments(path: str) -> Iterable[str]:
        """
        Iterate over the non-empty segments of a path.

        :param path: The path, e.g. ``/a//b/``.
        :returns: A generator of the segments, e.g. ``a`` and ``b``.
        """
        return (segment for segment in path.split("/") if segment)

    @classmethod
    def is_sensitive_request(cls, path: str) -> bool:
        """
        Return whether a path refers to a sensitive file.

        :param path: The normalized path.
        :returns: The result of :func:`is_sensitive_path`.
        """
        is_sensitive = is_sensitive_path(path)
        return is_sensitive


@lru_cache(maxsize=SENSITIVE_PATH_CACHE_SIZE)
def is_sensitive_path(path: str) -> bool:
    """
    Return whether a path or one of its segments matches :data:`SENSITIVE_FILES`.

    :param path: The normalized path.
    :returns: True if the path is sensitive.
    """
    normalized_full_path = path.lstrip("/")
    if normalized_full_path in EXACT_MATCHES:
        return True
    if GLOB_REGEX.match(normalized_full_path):
        return True

    for segment in path.split("/"):
        if not segment:
            continue
        if segment in EXACT_MATCHES:
            return True
        if GLOB_REGEX.match(segment):
            return True

    return False


def loggable_path(path: str) -> str:
    r"""
    Escape the non-printable characters of a path for a log message.

    :meth:`SmarterBlockSensitiveFilesMiddleware.normalize_path` decodes escape sequences such as ``%0A`` (newline) and
    ``%E2%80%A8`` (Unicode line separator). If they were logged unchanged, a client could split a log entry or forge an
    additional one. Each of these characters is replaced with its Python escape sequence, e.g. ``\n`` or `` ``. All
    printable characters, including non-ASCII ones, are retained.

    The normalized path contains no backslashes, so an escape sequence in the result can't originate from the client.

    :param path: The normalized path.
    :returns: The path as a single line.
    """
    characters = []
    for character in path:
        if character.isprintable():
            characters.append(character)
            continue
        # the unicode_escape codec writes a character as a Python string literal would: a newline
        # becomes the two characters backslash and n, and U+2028 the six characters  .
        escaped = character.encode("unicode_escape").decode("ascii")
        characters.append(escaped)
    loggable = "".join(characters)
    return loggable
