"""
Middleware that blocks requests targeting sensitive files, configuration artifacts, and common attack-probe endpoints.

This middleware detects suspicious path access attempts commonly associated
with automated scanners, vulnerability enumeration tools, credential
harvesting, and reconnaissance activity.

Key Features
============

- Blocks requests for sensitive files and directories
- Normalizes paths to reduce encoding bypasses
- Supports async and sync Django execution
- IP-based throttling for repeated suspicious requests
- Amnesty allowlist support
- In-memory sensitive-path inspection, with one precompiled pattern
- Unicode normalization and traversal protection
- Feature-flag enablement via Django Waffle

Threat Mitigation
=================

This middleware helps mitigate several classes of reconnaissance and
probing attacks, including:

- exposed environment file discovery
- source-control directory probing
- credential and key harvesting attempts
- database backup discovery
- framework fingerprinting
- phpMyAdmin and admin-panel scanning
- path traversal and encoding bypass attempts
- automated vulnerability scanners

On AWS, the ingress answers the most common probes first: each environment's Traefik routes refuse
``/.env``, ``/.git/``, ``*.php`` and ``wp-*`` on the platform host, the api host and the deployed
chatbots' hosts with a 403, before they reach a pod (smarter-infrastructure,
``aws/terraform/smarter/edge-probe-paths.tf``). This middleware remains the complete list, and the
defence for the hosts the ingress doesn't cover, such as a Proxy's custom host or a Custom Domain.

Behavior
========

For each request, the middleware:

#. Verifies middleware feature-flag enablement
#. Normalizes and decodes the request path
#. Applies amnesty allowlist checks
#. Detects sensitive path patterns, and lets any other request through
#. Resolves the client IP address
#. Applies IP-based throttling checks
#. Answers a sensitive path with the platform's ordinary ``404 Not Found``

A blocked path gets exactly the response of any url that does not exist, so a
scanner cannot tell that it was blocked, nor that the path is of interest.

On AWS, the cluster's ingress keeps its own log of these probes, with the
probing address, for 14 days (smarter-infrastructure,
``aws/terraform/kubernetes_ingress/ingress_log.tf``, issue #1279). It doesn't
answer them: this middleware does, for every host Smarter serves.

Repeated suspicious requests from the same client IP result in temporary
throttling of its sensitive-path requests: ``429 Too Many Requests``, with a
``Retry-After`` header of ``THROTTLE_TIMEOUT`` seconds, or ``HOLD_TIMEOUT`` for
a client that keeps coming back. Its other requests are served as usual.

Path Normalization
==================

Request paths undergo several normalization steps before inspection:

- repeated URL decoding
- Unicode normalization using ``NFKC``
- slash normalization
- null-byte removal
- duplicate slash collapsing
- traversal sequence normalization
- lowercase normalization

These transformations help mitigate common evasion techniques such as:

- double URL encoding
- mixed slash traversal
- Unicode homoglyph tricks
- null-byte injection

Sensitive Path Detection
========================

Sensitive resource detection supports:

- exact path matching
- glob-style wildcard matching
- segment-level inspection
- full-path inspection

Examples of protected resources include:

- ``.env``, and its copies (``.env1``, ``.env_copy``)
- ``wp-config.php``, and its copies under other names (``wp-config.txt``)
- ``settings.py``
- ``.git/``
- ``id_rsa``
- ``credentials.json``, ``.netrc``, ``.pypirc`` and ``.dev.vars``
- ``requirements.txt``
- ``composer.json``, and package managers' folders (``.composer``, ``node_modules``)
- any ``*.php``, and WordPress's and Laravel's paths (``wp-admin``, ``livewire``)
- VPN appliances' login pages (``global-protect``, ``+CSCOE+``, ``dana-na``)
- database dumps and archives (``*.sql``, ``*.zip``, ``*.tar.gz``), and backup copies (``~``, ``*.old``,
  ``*.save``, ``*.orig``)
- credentials in dotfiles (``.git-credentials``, ``.bash_history``, gcloud's ``.config``), and Spring
  Boot's ``actuator``
- Vite's build folder (``.vite/manifest.json``), outside ``/static/``

Probes of a host that Smarter doesn't serve, which
:class:`~smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware` rejects before this
middleware runs, count toward the same throttle: see
:meth:`SmarterBlockSensitiveFilesMiddleware.throttle_rejected_request`.

Amnesty Support
================

Certain paths may bypass inspection through:

- configured amnesty URL lists
- regex-based allowlist patterns

Amnesty checks are applied before sensitive-file detection.

Caching
========

The glob patterns are compiled once, into one regular expression, and each
process remembers the result for the most recent paths in memory. Nothing is
cached in Redis: the check costs microseconds, which is less than a round trip,
and a changed pattern list applies as soon as a process starts.

Throttle Configuration
======================

The middleware uses the following default limits:

- ``THROTTLE_LIMIT`` = 5 sensitive-path requests
- ``THROTTLE_TIMEOUT`` = 600 seconds
- ``NETWORK_THROTTLE_LIMIT`` = 10 sensitive-path requests from one network
- ``STRIKE_LIMIT`` = 2 times throttled, within ``STRIKE_WINDOW`` = 86400 seconds,
  before the client is held for ``HOLD_TIMEOUT`` = 86400 seconds

The throttle applies to sensitive paths only. A throttled client gets the ``429``
for each further probe, but its ordinary requests are served as usual: many
real users share one address (a campus network, an office's proxy, a mobile
carrier's NAT), and one machine's probes must not lock all of them out of the
console, the api or a deployed LLMClient's public chat (issue #1280).

Some scanners spread one sweep over several addresses of a network, and stay
under ``THROTTLE_LIMIT`` at each. So the probes of a network, the /24 of an
IPv4 address or the /64 of an IPv6 address, are also counted together, and at
``NETWORK_THROTTLE_LIMIT`` every address in it gets the ``429`` for its next
probes, for ``THROTTLE_TIMEOUT`` (issue #1321). Its ordinary requests are still
served.

Probe campaigns come back hours later, long after ``THROTTLE_TIMEOUT``. A
client throttled ``STRIKE_LIMIT`` times within ``STRIKE_WINDOW`` is held for
``HOLD_TIMEOUT``, so that each new sweep is answered with the ``429`` from its
first probe (issue #1281).

Throttle state is maintained per client IP, and per network, using the
application cache backend.

Cache keys use the format:

.. code-block:: text

   sensitive_files_throttle:<client_ip>   the client's probe count
   sensitive_files_strikes:<client_ip>    how many times it was throttled
   sensitive_files_hold:<client_ip>       set while it is held
   sensitive_files_network_throttle:<network>   the probe count of the client's network

Async Compatibility
===================

The middleware supports both synchronous and asynchronous Django
execution models.

Coroutine-based request handlers are detected automatically during
middleware initialization.

Async request execution delegates synchronous request processing through
``sync_to_async()``.

Feature Flags
=============

Middleware activation is controlled using Django Waffle:

- ``ENABLE_MIDDLEWARE_SENSITIVE_FILES``

When disabled, the middleware behaves as a transparent pass-through.

Logging
========

The middleware emits structured logs for:

- middleware initialization
- amnesty grants
- sensitive request blocking
- throttling events
- path normalization checks
- client IP resolution failures

The logs name the request's path, never the client's IP address, which is
personal data.

A scanner writes the path, and the normalization decodes it, so it may hold a
newline or Unicode's line separator. The logs write it through
:func:`loggable_path`, which escapes every character that can't be printed, so
that a probe can neither split its log entry nor forge another (issue #1327).

Classes
========

.. autosummary::
   :toctree: generated/

   SmarterBlockSensitiveFilesMiddleware

Dependencies
============

- Django
- asgiref
- Django Waffle
- application cache backend

Warnings
========

IP-based throttling may affect multiple users sharing the same public IP
address.

Care should be taken when deploying behind proxies or load balancers to
ensure correct client IP extraction.

Overly broad amnesty patterns may unintentionally weaken protection.

Notes
=====

This middleware depends on helper functionality provided by
:class:`smarter.common.mixins.SmarterMiddlewareMixin`.

Sensitive file inspection intentionally favors defensive matching and
may block requests resembling common attack patterns even if the target
resource does not exist.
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
        # copies of wp-config.php under another name, e.g. /wp-config.txt, which a web server sends as
        # plain text, and Vite's build folder, whose manifest maps a single-page app's bundles. The
        # console's own build is under /static/, which the amnesty patterns exempt (issue #1344).
        "wp-config.*",
        ".vite",
    }
)

EXACT_MATCHES = frozenset(pattern for pattern in SENSITIVE_FILES if "*" not in pattern)
GLOB_MATCHES = frozenset(pattern for pattern in SENSITIVE_FILES if "*" in pattern)

GLOB_REGEX = re.compile("|".join(fnmatch.translate(pattern) for pattern in sorted(GLOB_MATCHES)))
"""Every pattern of :data:`GLOB_MATCHES`, compiled once into one regular expression."""

SENSITIVE_PATH_CACHE_SIZE = 4096
"""How many recent paths each process remembers the result of :func:`is_sensitive_path` for."""

REPEATED_SLASHES = re.compile(r"/+")
"""Collapses repeated slashes in a request path."""


class SmarterBlockSensitiveFilesMiddleware(SmarterMiddlewareMixin):
    """
    Middleware that blocks requests probing for sensitive files.

    **Features:**

    - ASGI and WSGI compatible
    - Path normalization
    - Amnesty support
    - Request throttling
    - In-memory inspection
    """

    THROTTLE_LIMIT = 5
    THROTTLE_TIMEOUT = 600
    NETWORK_THROTTLE_LIMIT = 10
    STRIKE_LIMIT = 2
    STRIKE_WINDOW = 86400
    HOLD_TIMEOUT = 86400

    def __init__(self, get_response: GetResponseCallable | AsyncGetResponseCallable) -> None:
        super().__init__(get_response)

        self.allowed_patterns = ALLOWED_PATTERNS

    def __call__(self, request: HttpRequest) -> HttpResponseBase | Awaitable[HttpResponseBase]:
        """
        Inspect a request synchronously, or hand it to :meth:`__acall__` in async mode.

        An amnesty path, or a request while ``ENABLE_MIDDLEWARE_SENSITIVE_FILES`` is off, passes
        through untouched.

        :param request: The incoming request.
        :returns: A ``429`` if the client is throttled, the platform's ``404`` for a sensitive
            path, or otherwise the next handler's response (a coroutine in async mode).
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
        Inspect a request in async mode, running the synchronous inspection in a thread.

        :param request: The incoming request.
        :returns: A ``429`` if the client is throttled, the platform's ``404`` for a sensitive
            path, or otherwise the next handler's response.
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
        """Return the formatted class name for logging.

        It names the instance, not a request.
        """
        class_name = f"{__name__}.{self.__class__.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    def _inspect_request(
        self,
        request: HttpRequest,
    ) -> HttpResponse | None:
        """
        Check a request's path against the amnesty list and the sensitive files, and its client against the throttle.

        Only a sensitive path is answered here. Any other request passes, even from a throttled client:
        many real users share one address, and one machine's probes must not lock them all out
        (issue #1280). An ordinary request therefore costs no cache round trip.

        Side effect: a sensitive path adds one to the client's probe count in the cache.

        :param request: The incoming request.
        :returns: A ``429`` if the path is sensitive and the client is throttled, the platform's ``404``
            for any other sensitive path, or None to let the request through.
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
        Count a probe that an earlier middleware rejected, and answer it with a ``429`` if its client is throttled.

        :class:`~smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware` comes before
        this middleware, and rejects, with a 400, a request for a host that Smarter doesn't serve.
        Most scanners probe a deployed LLMClient's host, which they find in the certificate
        transparency logs, for files that don't belong to it (``/.env``, ``/wp-login.php``). Before
        this method, those probes counted toward no throttle, and a scanner could send hundreds.

        A sensitive path adds one to the client's probe count, exactly as it would on a host that
        Smarter serves. Any other path is left to the caller's own 400, as in :meth:`_inspect_request`.

        :param request: The request that the caller rejected.
        :returns: A ``429`` if the path is sensitive and the client is throttled, otherwise None.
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
        Log a throttled request, and return its ``429``, with a ``Retry-After`` of the throttle's length.

        :param normalized_path: The request's normalized path, for the log.
        :param retry_after: The throttle's length in seconds: ``THROTTLE_TIMEOUT``, or ``HOLD_TIMEOUT``
            for a client that is held.
        :returns: The ``429`` response.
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
        Normalize a request path, to defeat traversal and encoding bypasses.

        The path is url-decoded twice, NFKC-normalized, its backslashes turned into slashes, its
        null bytes removed, its repeated slashes collapsed, its traversal resolved, and lower-cased.

        :param path: The raw request path.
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
        Return whether a path is exempt from the sensitive-file check.

        A path is exempt when it is an amnesty url, or when it or one of its segments matches an
        allowed pattern.

        :param path: The normalized request path.
        :returns: True if the path is exempt.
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
        Return whether a client has reached the throttle limit of sensitive-file probes, or is held.

        While the cache can't be read, e.g. during a Redis outage, no client is throttled (issue #1091).

        :param client_ip: The client's ip address.
        :returns: True if :meth:`throttle_timeout` gives a timeout.
        """
        retry_after = self.throttle_timeout(client_ip)
        is_throttled = retry_after is not None
        return is_throttled

    def throttle_timeout(self, client_ip: str) -> int | None:
        """
        Return how long a throttled client must wait, in seconds, or None if it isn't throttled.

        Reads the client's probe count and hold, and its network's probe count, in one cache round
        trip. While the cache can't be read, e.g. during a Redis outage, no client is throttled
        (issue #1091).

        :param client_ip: The client's ip address.
        :returns: ``HOLD_TIMEOUT`` if the client is held, ``THROTTLE_TIMEOUT`` if its count is at least
            ``THROTTLE_LIMIT`` or its network's is at least ``NETWORK_THROTTLE_LIMIT``, otherwise None.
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
        Add one to the probe counts of a client and of its network, and reset their ``THROTTLE_TIMEOUT``.

        The probe that brings the client's count to ``THROTTLE_LIMIT`` throttles the client, and is a
        strike (:meth:`add_strike`). A network gets no strikes, so it is never held. While the cache
        can't be written, e.g. during a Redis outage, the probe isn't counted.

        :param client_ip: The client's ip address.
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
        Add one to a probe count in the cache, and reset its ``THROTTLE_TIMEOUT``.

        The caller handles cache errors.

        :param key: The count's cache key.
        :returns: The new count.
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
        Count one more time that a client was throttled, and hold it once it reaches ``STRIKE_LIMIT``.

        A strike is remembered for ``STRIKE_WINDOW`` from the client's first, so a scanner that comes
        back within a day is held for ``HOLD_TIMEOUT`` (issue #1281). The caller handles cache errors.

        :param client_ip: The client's ip address.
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
        Return the cache key of a client's probe count.

        :param client_ip: The client's ip address.
        :returns: The cache key.
        """
        return f"sensitive_files_throttle:{client_ip}"

    @staticmethod
    def get_network_throttle_key(client_ip: str) -> str:
        """
        Return the cache key of the probe count of a client's network, its /24 for IPv4 or /64 for IPv6.

        :param client_ip: The client's ip address.
        :returns: The cache key.
        """
        network = network_of(client_ip)
        return f"sensitive_files_network_throttle:{network}"

    @staticmethod
    def get_strikes_key(client_ip: str) -> str:
        """
        Return the cache key of how many times a client was throttled.

        :param client_ip: The client's ip address.
        :returns: The cache key.
        """
        return f"sensitive_files_strikes:{client_ip}"

    @staticmethod
    def get_hold_key(client_ip: str) -> str:
        """
        Return the cache key that is set while a client is held.

        :param client_ip: The client's ip address.
        :returns: The cache key.
        """
        return f"sensitive_files_hold:{client_ip}"

    @staticmethod
    def iter_path_segments(path: str) -> Iterable[str]:
        """
        Return the non-empty segments of a path, e.g. ``a`` and ``b`` for ``/a//b/``.

        :param path: The path.
        :returns: A generator of the segments.
        """
        return (segment for segment in path.split("/") if segment)

    @classmethod
    def is_sensitive_request(cls, path: str) -> bool:
        """
        Return whether a normalized path asks for a sensitive file.

        :param path: The normalized request path.
        :returns: True if the path, or one of its segments, is a sensitive file.
        """
        is_sensitive = is_sensitive_path(path)
        return is_sensitive


@lru_cache(maxsize=SENSITIVE_PATH_CACHE_SIZE)
def is_sensitive_path(path: str) -> bool:
    """
    Return whether a normalized path, or one of its segments, matches a sensitive file.

    The path matches when it, or a segment of it, is one of :data:`EXACT_MATCHES`, or matches
    :data:`GLOB_REGEX`. It is pure, so each process remembers the most recent results.

    :param path: The normalized request path.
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
    Return a path with every character that can't be printed escaped, for a log message.

    A scanner writes a probe's path, and :meth:`SmarterBlockSensitiveFilesMiddleware.normalize_path`
    decodes it: ``%0A`` becomes a newline, and ``%E2%80%A8`` Unicode's line separator. Logged as it
    is, such a path splits its log entry in two, or forges a second one (issue #1327). Each such
    character is written as its Python escape instead, e.g. ``\n`` or `` ``. Every other
    character, non-ASCII ones included, is kept. The normalization turns backslashes into slashes,
    so an escape in the log is never one that the scanner wrote.

    :param path: The normalized request path.
    :returns: The path, on one line, safe to log.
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
