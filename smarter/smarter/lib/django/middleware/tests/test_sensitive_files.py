"""Test cases for the SmarterBlockSensitiveFilesMiddleware class."""

# pylint: disable=W0718,W0212

import asyncio
import fnmatch
import unittest
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.core.handlers.exception import response_for_exception
from django.http import Http404, HttpResponse
from django.test import RequestFactory

from smarter.lib.django import waffle
from smarter.lib.django.middleware.sensitive_files import (
    GLOB_MATCHES,
    GLOB_REGEX,
    SmarterBlockSensitiveFilesMiddleware,
    is_sensitive_path,
    loggable_path,
)
from smarter.lib.unittest.cache_outage import cache_outage_error, unreachable_cache
from smarter.lib.unittest.narrowing import http_response


class TestSmarterBlockSensitiveFilesMiddleware(unittest.TestCase):
    """Test the SmarterBlockSensitiveFilesMiddleware class."""

    # The middleware is tested with its waffle switch on, whatever the switch's value in the database.
    switch = waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_SENSITIVE_FILES

    def setUp(self):
        original = waffle.switch_is_active
        patcher = patch(
            "smarter.lib.django.waffle.switch_is_active",
            side_effect=lambda name: True if name == self.switch else original(name),
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.get_response = MagicMock(return_value=HttpResponse("OK"))
        self.middleware = SmarterBlockSensitiveFilesMiddleware(self.get_response)
        self.factory = RequestFactory()
        self.ip_count = 0

    def public_ip(self) -> str:
        """Return a new public ip, in a network of its own, whose throttle counts are deleted after the test."""
        self.ip_count += 1
        ip = f"8.{100 + self.ip_count // 250}.{self.ip_count % 250}.1"
        self.forget(ip)
        return ip

    def forget(self, ip: str) -> None:
        """Delete the throttle counts of an ip and of its network, now and after the test."""
        keys = [
            self.middleware.get_network_throttle_key(ip),
            self.middleware.get_throttle_key(ip),
            self.middleware.get_strikes_key(ip),
            self.middleware.get_hold_key(ip),
        ]
        cache.delete_many(keys)
        self.addCleanup(cache.delete_many, keys)

    def expire_counts(self, ip: str) -> None:
        """Delete the probe counts of an ip and of its network, as THROTTLE_TIMEOUT does."""
        cache.delete_many([self.middleware.get_throttle_key(ip), self.middleware.get_network_throttle_key(ip)])

    def throttle(self, ip: str) -> None:
        """Send THROTTLE_LIMIT probes from an ip, each answered with the 404, which throttles it."""
        for _ in range(self.middleware.THROTTLE_LIMIT):
            resp = http_response(self.middleware(self.make_request("/.env", ip=ip)))
            self.assertEqual(resp.status_code, 404)

    def make_request(self, path, ip=None):
        """Return a request from a public ip: the middleware ignores requests whose client ip it can't find."""
        return self.factory.get(path, REMOTE_ADDR=ip or self.public_ip())

    def test_sensitive_file_blocked(self):
        for sensitive in [
            "/.env",
            "/config.php",
            "/db.sqlite3",
            "/backup.sql",
            "/.git/config",
            "/credentials.json",
            "/.netrc",
            "/.pypirc",
            "/.dev.vars",
            "/secrets.json",
            "/id_rsa",
            "/package-lock.json",
            "/Gemfile.lock",
            "/requirements.txt",
            "/ecp/Current/exporttool/microsoft.exchange.ediscovery.exporttool.application",
            # what scanners probed production for, and got an ordinary 404 that counted toward no throttle.
            "/wp-login.php",
            "/blog/wp-login.php",
            "/wp-json",
            "/livewire/livewire.js",
            "/sanctum/csrf-cookie",
            "/cgi-bin/welcome",
            "/global-protect/login.esp",
            "/+CSCOE+/logon.html",
            "/dana-na/auth/url_default/welcome.cgi",
            "/logon/LogonPoint/index.html",
            "/remote/login",
            "/sslvpn/login/login",
            "/userportal/webpages/myaccount/login.jsp",
            "/vpn/index.html",
            "/wp-config.txt",
            "/blog/wp-config.bak2",
            "/.vite/manifest.json",
            # issue #1307: dumps and archives, credential dotfiles, Spring Boot's actuator, editors' backups.
            "/backup.zip",
            "/backup.tar.gz",
            "/dump.sql",
            "/database.sql",
            "/.bash_history",
            "/.git-credentials",
            "/.github/copilot-instructions.md",
            "/.config/gcloud/application_default_credentials.json",
            "/actuator/heapdump",
            "/wp-config.php~",
            # issue #1314: copies of .env, .old, .save and .orig backups, package managers' folders.
            "/.env1",
            "/.env2",
            "/.env_copy",
            "/phpinfo.php.old",
            "/phpinfo.php.save",
            "/config.php.orig",
            "/.composer/auth.json",
            "/node_modules/.package-lock.json",
            # issue #1364: Apache's status and info pages, and kubectl's configuration folder.
            "/server-status",
            "/server-info",
            "/.kube/config",
        ]:
            with self.subTest(sensitive=sensitive):
                req = self.make_request(sensitive)
                resp = http_response(self.middleware(req))
                self.assertEqual(resp.status_code, 404, f"Failed to block sensitive file: {sensitive}")

    def test_sensitive_file_blocked_case_insensitive(self):
        req = self.make_request("/ID_RSA")
        resp = http_response(self.middleware(req))
        self.assertEqual(resp.status_code, 404, "Failed to block case-insensitive sensitive file")

    def test_sensitive_file_partial_match(self):
        # Should block if sensitive file string is anywhere in the path
        req = self.make_request("/foo/bar/.env.local")
        resp = http_response(self.middleware(req))
        self.assertEqual(resp.status_code, 404, "Failed to block partial match of sensitive file")

    def test_sensitive_file_extension_wildcard(self):
        # Should block for wildcard extensions
        req = self.make_request("/foo/bar/secret.pem")
        resp = http_response(self.middleware(req))
        self.assertEqual(resp.status_code, 404, "Failed to block sensitive file with wildcard extension .pem")
        req = self.make_request("/foo/bar/backup.bak")
        resp = http_response(self.middleware(req))
        self.assertEqual(resp.status_code, 404, "Failed to block sensitive file with wildcard extension .bak")

    def test_amnesty_patterns_allowed(self):
        for amnesty in [
            "/dashboard/account/password-reset-link/abc/def/",
            "/docs/json-schema/sqlconnection/",
            "/api/v1/cli/schema/sqlconnection/",
            "/docs/manifest/sqlconnection/",
            "/admin/journal/samjournal",
            "/admin/journal/samjournal/foo/bar",
            "/static/react/.vite/manifest.json",
        ]:
            with self.subTest(amnesty=amnesty):
                req = self.make_request(amnesty)
                resp = http_response(self.middleware(req))
                self.assertIsInstance(resp, HttpResponse, f"Failed to allow amnesty pattern: {amnesty}")
                self.assertNotEqual(resp.status_code, 404, f"Incorrectly blocked amnesty pattern: {amnesty}")
                self.assertEqual(resp.content, b"OK", f"Incorrect response content for amnesty pattern: {amnesty}")

    def test_non_sensitive_non_amnesty_allowed(self):
        req = self.make_request("/some/normal/path/")
        resp = http_response(self.middleware(req))
        self.assertIsInstance(resp, HttpResponse, "Failed to allow non-sensitive, non-amnesty path")
        self.assertNotEqual(resp.status_code, 404, "Incorrectly blocked non-sensitive, non-amnesty path")
        self.assertEqual(resp.content, b"OK", "Incorrect response content for non-sensitive, non-amnesty path")

    def test_amnesty_pattern_does_not_grant_for_similar_but_not_exact(self):
        # Should be blocked if not matching amnesty pattern exactly
        req = self.make_request("/dashboard/account/password-reset-link/abc/")
        resp = http_response(self.middleware(req))
        # Not enough segments, so not amnesty, should be allowed (not sensitive)
        self.assertIsInstance(resp, HttpResponse, "Failed to allow non-sensitive, non-amnesty path")
        self.assertNotEqual(resp.status_code, 404, "Incorrectly blocked non-sensitive, non-amnesty path")

        req = self.make_request("/dashboard/account/password-reset-link/abc/def/ghi/")
        resp = http_response(self.middleware(req))
        # Too many segments, not amnesty, but not sensitive either
        self.assertIsInstance(resp, HttpResponse, "Failed to allow non-sensitive, non-amnesty path")
        self.assertNotEqual(resp.status_code, 404, "Incorrectly blocked non-sensitive, non-amnesty path")

    def test_sensitive_file_with_query_string(self):
        req = self.make_request("/.env?foo=bar")
        resp = http_response(self.middleware(req))
        self.assertEqual(resp.status_code, 404, "Failed to block sensitive file with query string")

    def test_sensitive_file_with_subdirectory(self):
        req = self.make_request("/foo/.git/config")
        resp = http_response(self.middleware(req))
        self.assertEqual(resp.status_code, 404, "Failed to block sensitive file, /foo/.git/config, within subdirectory")

    def test_multiple_sensitive_files_in_path(self):
        req = self.make_request("/backup/db.sqlite3")
        resp = http_response(self.middleware(req))
        self.assertEqual(resp.status_code, 404, "Failed to block path with multiple sensitive files")

    def test_allowed_pattern_with_sensitive_file(self):
        # If path matches amnesty pattern, it should be allowed even if it contains sensitive file string
        req = self.make_request("/dashboard/account/password-reset-link/.env/def/")
        resp = http_response(self.middleware(req))
        self.assertIsInstance(resp, HttpResponse, "Failed to allow amnesty pattern with sensitive file")
        self.assertNotEqual(resp.status_code, 404, "Incorrectly blocked amnesty pattern with sensitive file")
        self.assertEqual(resp.content, b"OK", "Incorrect response content for amnesty pattern with sensitive file")

    def test_throttle(self):
        """Test that a client is throttled after THROTTLE_LIMIT blocked requests, for its next sensitive path."""
        ip = self.public_ip()
        self.throttle(ip)
        self.assertTrue(self.middleware.is_throttled(ip))
        resp = http_response(self.middleware(self.make_request("/.git/config", ip=ip)))
        self.assertEqual(resp.status_code, 429)
        self.assertEqual(resp["Retry-After"], str(self.middleware.THROTTLE_TIMEOUT))
        self.assertIn(b"Too many suspicious requests", resp.content)

    def test_throttled_client_ordinary_requests_pass(self):
        """
        A throttled address's ordinary requests are served (issue #1280).

        Many real users share one address, e.g. a campus network: one machine's probes must not lock
        them out of the console, the api or a deployed LLMClient's public chat.
        """
        ip = self.public_ip()
        self.throttle(ip)
        for path in ("/", "/login/", "/api/v1/cli/whoami/", "/config/"):
            with self.subTest(path=path):
                resp = http_response(self.middleware(self.make_request(path, ip=ip)))
                self.assertEqual(resp.content, b"OK")

    def test_ordinary_request_does_not_read_the_cache(self):
        """An ordinary request costs no cache round trip: only a sensitive path reads the throttle."""
        with patch("smarter.lib.django.middleware.sensitive_files.cache") as redis_cache:
            resp = http_response(self.middleware(self.make_request("/some/normal/path/")))
        self.assertEqual(resp.content, b"OK")
        redis_cache.get_many.assert_not_called()
        redis_cache.incr.assert_not_called()

    def test_first_throttle_is_one_strike(self):
        """Being throttled once is one strike, and the client is not held."""
        ip = self.public_ip()
        self.throttle(ip)
        self.assertEqual(cache.get(self.middleware.get_strikes_key(ip)), 1)
        self.assertIsNone(cache.get(self.middleware.get_hold_key(ip)))
        self.assertEqual(self.middleware.throttle_timeout(ip), self.middleware.THROTTLE_TIMEOUT)

    def test_scan_spread_over_a_network_is_throttled(self):
        """
        Probes from several addresses of one network are throttled together (issue #1321).

        Each address stays under THROTTLE_LIMIT, as in the scan that the issue describes. The network's
        ordinary requests, and other networks' probes, are answered as usual.
        """
        addresses = [f"8.99.1.{number}" for number in range(1, 9)]
        for ip in addresses:
            self.forget(ip)
        with self.assertLogs("smarter.lib.django.middleware.sensitive_files", level="WARNING") as logs:
            for number in range(self.middleware.NETWORK_THROTTLE_LIMIT):
                ip = addresses[number % len(addresses)]
                resp = http_response(self.middleware(self.make_request("/.env", ip=ip)))
                self.assertEqual(resp.status_code, 404)
        output = "\n".join(logs.output)
        self.assertIn("throttling a network after 10 probes", output)
        self.assertNotIn("8.99.1.", output)

        resp = http_response(self.middleware(self.make_request("/.env", ip=addresses[-1])))
        self.assertEqual(resp.status_code, 429)
        self.assertEqual(resp["Retry-After"], str(self.middleware.THROTTLE_TIMEOUT))

        ordinary = http_response(self.middleware(self.make_request("/", ip=addresses[-1])))
        self.assertEqual(ordinary.content, b"OK")
        elsewhere = http_response(self.middleware(self.make_request("/.env")))
        self.assertEqual(elsewhere.status_code, 404)

    def test_repeat_prober_is_held(self):
        """A client throttled STRIKE_LIMIT times within STRIKE_WINDOW is held for HOLD_TIMEOUT (issue #1281)."""
        ip = self.public_ip()
        self.throttle(ip)
        # the first throttle ends: its count expires, its strike stays.
        self.expire_counts(ip)
        self.assertFalse(self.middleware.is_throttled(ip))

        with self.assertLogs("smarter.lib.django.middleware.sensitive_files", level="WARNING") as logs:
            self.throttle(ip)
        output = "\n".join(logs.output)
        self.assertIn("holding a client throttled 2 times", output)
        self.assertNotIn(ip, output)

        self.assertEqual(self.middleware.throttle_timeout(ip), self.middleware.HOLD_TIMEOUT)
        # held even after the probe count expires.
        self.expire_counts(ip)
        resp = http_response(self.middleware(self.make_request("/.env", ip=ip)))
        self.assertEqual(resp.status_code, 429)
        self.assertEqual(resp["Retry-After"], str(self.middleware.HOLD_TIMEOUT))
        # its ordinary requests are still served.
        ok = http_response(self.middleware(self.make_request("/", ip=ip)))
        self.assertEqual(ok.content, b"OK")

    def test_expired_strikes_do_not_hold(self):
        """Once STRIKE_WINDOW passes, the next throttle is a first strike again, and short."""
        ip = self.public_ip()
        self.throttle(ip)
        self.expire_counts(ip)
        cache.delete(self.middleware.get_strikes_key(ip))
        self.throttle(ip)
        self.assertIsNone(cache.get(self.middleware.get_hold_key(ip)))
        self.assertEqual(self.middleware.throttle_timeout(ip), self.middleware.THROTTLE_TIMEOUT)

    def test_rejected_host_repeat_prober_is_held(self):
        """Probes of a host Smarter doesn't serve count toward the strikes too."""
        ip = self.public_ip()
        for _ in range(2):
            self.expire_counts(ip)
            for _ in range(self.middleware.THROTTLE_LIMIT):
                self.assertIsNone(self.middleware.throttle_rejected_request(self.make_request("/.env", ip=ip)))
        resp = self.middleware.throttle_rejected_request(self.make_request("/.env", ip=ip))
        assert resp is not None
        self.assertEqual(resp.status_code, 429)
        self.assertEqual(resp["Retry-After"], str(self.middleware.HOLD_TIMEOUT))

    def test_strike_not_recorded_while_the_cache_fails(self):
        """A cache failure while recording a strike is logged once, and the client is not held."""
        ip = self.public_ip()
        failing_cache = MagicMock()
        failing_cache.incr.return_value = self.middleware.THROTTLE_LIMIT
        failing_cache.add.side_effect = cache_outage_error()
        with (
            patch("smarter.lib.django.middleware.sensitive_files.cache", failing_cache),
            self.assertLogs("smarter.lib.django.middleware.sensitive_files", level="WARNING") as logs,
        ):
            self.middleware.increment_throttle(ip)
        self.assertEqual(len(logs.output), 1)
        self.assertIn("not counting the probe", logs.output[0])
        self.assertNotIn("Traceback", logs.output[0])
        hold_key = self.middleware.get_hold_key(ip)
        for call in failing_cache.set.call_args_list:
            self.assertNotEqual(call.args[0], hold_key)

    def test_throttle_log_names_the_path_not_the_client_ip(self):
        """Test that the throttled warning names the request's path, never the client's ip, which is personal data."""
        ip = self.public_ip()
        for _ in range(self.middleware.THROTTLE_LIMIT):
            self.middleware(self.make_request("/.env", ip=ip))
        with patch("smarter.lib.django.middleware.sensitive_files.logger") as mock_logger:
            resp = http_response(self.middleware(self.make_request("/.env.remote", ip=ip)))
        self.assertEqual(resp.status_code, 429)
        mock_logger.warning.assert_called_once()
        args = mock_logger.warning.call_args.args
        self.assertIn("/.env.remote", args)
        self.assertNotIn(ip, " ".join(str(arg) for arg in args))

    def test_loggable_path(self):
        """A printable path, non-ASCII included, is logged as it is; newlines and line separators are escaped."""
        self.assertEqual(loggable_path("/.env"), "/.env")
        self.assertEqual(loggable_path("/a:\u201d,1)/default.aspx"), "/a:\u201d,1)/default.aspx")
        self.assertEqual(loggable_path("/a\nb\rc\td\u2028e"), "/a\\nb\\rc\\td\\u2028e")

    def test_blocked_log_escapes_line_breaks_in_the_path(self):
        """A decoded newline or line separator in a probe's path can't split or forge a log entry (issue #1327)."""
        with patch("smarter.lib.django.middleware.sensitive_files.logger") as mock_logger:
            resp = http_response(self.middleware(self.make_request("/a%0AINFO%20forged%E2%80%A8b/.env")))
        self.assertEqual(resp.status_code, 404)
        mock_logger.warning.assert_called_once()
        logged_path = mock_logger.warning.call_args.args[1]
        self.assertEqual(logged_path, "/a\\ninfo forged\\u2028b/.env")
        self.assertNotIn("\n", logged_path)
        self.assertNotIn("\u2028", logged_path)

    def test_requests_pass_while_the_cache_is_down(self):
        """During a Redis outage, e.g. /jsi18n/ is served rather than answering 500 (issue #1091)."""
        with (
            patch("smarter.lib.django.middleware.sensitive_files.cache", unreachable_cache()),
            self.assertLogs("smarter.lib.django.middleware.sensitive_files", level="WARNING") as logs,
        ):
            ok = http_response(self.middleware(self.make_request("/jsi18n/")))
            blocked = http_response(self.middleware(self.make_request("/.env")))
        self.assertEqual(ok.content, b"OK")
        # a sensitive path is still blocked: only its count is lost.
        self.assertEqual(blocked.status_code, 404)
        output = "\n".join(logs.output)
        self.assertIn("not throttling", output)
        self.assertIn("not counting the probe", output)
        self.assertNotIn("Traceback", output)

    def test_blocked_path_looks_like_any_missing_page(self):
        """Test that a blocked path gets the platform's ordinary 404, with no sign that it was blocked."""
        resp = http_response(self.middleware(self.make_request("/.env")))
        missing = response_for_exception(self.make_request("/no-such-page/"), Http404())
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.content, missing.content)
        self.assertNotIn(b"blocked", resp.content.lower())

    def test_private_ip_is_not_inspected(self):
        """Test that a request whose client ip is private, e.g. from inside the cluster, is not blocked."""
        resp = http_response(self.middleware(self.make_request("/.env", ip="10.0.0.1")))
        self.assertEqual(resp.content, b"OK")

    def test_switch_off(self):
        """Test that nothing is blocked when the waffle switch is off."""
        with patch("smarter.lib.django.waffle.switch_is_active", return_value=False):
            self.assertEqual(http_response(self.middleware(self.make_request("/.env"))).content, b"OK")

    def test_health_check_amnesty(self):
        self.assertEqual(http_response(self.middleware(self.make_request("/healthz/"))).content, b"OK")

    def test_normalize_path(self):
        normalize = SmarterBlockSensitiveFilesMiddleware.normalize_path
        self.assertEqual(normalize("/a//b/../.ENV"), "/a/.env")
        self.assertEqual(normalize("/a/%252eenv"), "/a/.env")
        self.assertEqual(normalize("a\\b\x00c"), "/a/bc")

    def test_async(self):
        """Test that an async middleware blocks a sensitive file, and passes a normal path through."""

        async def get_response(request):
            return HttpResponse("async OK")

        middleware = SmarterBlockSensitiveFilesMiddleware(get_response)
        with patch("smarter.lib.django.waffle.async_switch_is_active", return_value=True):
            blocked = middleware(self.make_request("/.env"))
            assert asyncio.iscoroutine(blocked)
            self.assertEqual(http_response(asyncio.run(blocked)).status_code, 404)
            allowed = middleware(self.make_request("/normal/"))
            assert asyncio.iscoroutine(allowed)
            self.assertEqual(http_response(asyncio.run(allowed)).content, b"async OK")
        with patch("smarter.lib.django.waffle.async_switch_is_active", return_value=False):
            unblocked = middleware(self.make_request("/.env"))
            assert asyncio.iscoroutine(unblocked)
            self.assertEqual(http_response(asyncio.run(unblocked)).content, b"async OK")

    def test_is_sensitive_path(self):
        """Test exact names and glob patterns, against the whole path and each of its segments."""
        self.assertTrue(is_sensitive_path("/.env"))
        self.assertTrue(is_sensitive_path("/app/.git/config"))
        self.assertTrue(is_sensitive_path("/backups/server.key"))
        self.assertTrue(is_sensitive_path("/a/b/.env"))
        self.assertFalse(is_sensitive_path("/api/v1/cli/apply/"))
        self.assertFalse(is_sensitive_path("/"))

    def test_glob_regex_matches_like_fnmatch(self):
        """Test that the one compiled regex answers as fnmatch does with each pattern."""
        samples = [
            "server.key",
            "site.bak",
            "app.log",
            "id_rsa",
            "config.php.bak",
            "index.html",
            "readme",
            ".env.local",
            "dump.sql",
            "backup.tar.gz",
            "www.zip",
            ".bash_history",
            "history",
            "wp-config.php~",
            "wp-config.txt",
            "wp-config",
            ".env1",
            ".env_copy",
            "environment",
            "phpinfo.php.old",
            "phpinfo.php.save",
            "config.php.orig",
            "old",
            "hold",
        ]
        for sample in samples:
            expected = any(fnmatch.fnmatch(sample, pattern) for pattern in GLOB_MATCHES)
            with self.subTest(sample=sample):
                self.assertEqual(bool(GLOB_REGEX.match(sample)), expected)

    def test_platform_paths_are_not_sensitive(self):
        """The new names match whole segments only: the platform's own paths that resemble them pass."""
        for path in (
            "/remote/",
            "/vpn/",
            "/docs/php/",
            "/api/v1/cli/login/",
            "/login/",
            "/history/",
            "/credentials/",
            "/backups/",
            "/api/v1/prompt/history/prompt/",
            "/environment/",
            "/old/",
            "/save/",
            "/hold/",
            "/status/",
            "/kube/",
        ):
            with self.subTest(path=path):
                self.assertFalse(is_sensitive_path(path))

    def test_throttle_rejected_request_counts_sensitive_paths(self):
        """A probe that an earlier middleware rejected counts toward the throttle, and a throttled client gets 429."""
        ip = self.public_ip()
        for _ in range(self.middleware.THROTTLE_LIMIT):
            self.assertIsNone(self.middleware.throttle_rejected_request(self.make_request("/.env", ip=ip)))
        self.assertTrue(self.middleware.is_throttled(ip))
        resp = self.middleware.throttle_rejected_request(self.make_request("/wp-json/", ip=ip))
        assert resp is not None
        self.assertEqual(resp.status_code, 429)
        self.assertEqual(resp["Retry-After"], str(self.middleware.THROTTLE_TIMEOUT))
        # a path that isn't sensitive is left to the caller's own 400.
        self.assertIsNone(self.middleware.throttle_rejected_request(self.make_request("/no-such-page/", ip=ip)))

    def test_throttle_rejected_request_ignores_other_paths(self):
        """A rejected path that isn't sensitive, or from a private ip, counts toward no throttle."""
        ip = self.public_ip()
        for _ in range(self.middleware.THROTTLE_LIMIT + 1):
            self.assertIsNone(self.middleware.throttle_rejected_request(self.make_request("/no-such-page/", ip=ip)))
        self.assertFalse(self.middleware.is_throttled(ip))
        for _ in range(self.middleware.THROTTLE_LIMIT + 1):
            self.assertIsNone(self.middleware.throttle_rejected_request(self.make_request("/.env", ip="10.0.0.1")))

    def test_throttle_rejected_request_switch_off(self):
        """Nothing is counted while the waffle switch is off."""
        ip = self.public_ip()
        with patch("smarter.lib.django.waffle.switch_is_active", return_value=False):
            for _ in range(self.middleware.THROTTLE_LIMIT):
                self.middleware.throttle_rejected_request(self.make_request("/.env", ip=ip))
        self.assertFalse(self.middleware.is_throttled(ip))

    def test_inspection_does_not_use_the_cache(self):
        """The check is in memory: it costs no Redis round trip, and caches nothing in Redis."""
        with patch("smarter.lib.django.middleware.sensitive_files.cache") as redis_cache:
            redis_cache.get_many.return_value = 0
            SmarterBlockSensitiveFilesMiddleware.is_sensitive_request("/a/b/c/")
        redis_cache.set.assert_not_called()
