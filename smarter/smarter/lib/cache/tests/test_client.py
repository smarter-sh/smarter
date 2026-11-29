"""Test cases for smarter.lib.cache.client, the cache's circuit breaker (issue #1096)."""

import inspect
import time
from unittest.mock import MagicMock, patch

from django.conf import settings
from django_redis.cache import RedisCache
from django_redis.client import DefaultClient
from django_redis.exceptions import ConnectionInterrupted
from kombu.exceptions import OperationalError as KombuOperationalError
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import ResponseError
from redis.exceptions import TimeoutError as RedisTimeoutError

from smarter.lib.cache import client as client_module
from smarter.lib.cache.client import (
    GUARDED_COMMANDS,
    UNGUARDED_COMMANDS,
    CircuitBreaker,
    CircuitBreakerClient,
    circuit_open_error,
    get_breaker,
    is_unreachable,
    reset_breakers,
    server_name,
)
from smarter.lib.cache.exceptions import CACHE_EXCEPTIONS
from smarter.lib.unittest.base_classes import SmarterTestBase

MODULE = "smarter.lib.cache.client"
OPEN_SECONDS = 5.0
LOCATION = "redis://someone:not-a-real-password@redis.circuit-breaker.test:6379/1"
"""A Redis that no test reaches: each test that sends a command gives the client a fake connection."""

CLIENT_HELPERS = (
    "get_next_client_index",
    "get_client",
    "get_client_with_index",
    "connect",
    "disconnect",
    "decode",
    "encode",
    "make_key",
    "make_pattern",
    "close",
    "do_close_clients",
)
"""The public ``DefaultClient`` methods that aren't commands, which the breaker leaves alone."""


class FakeClock:
    """A ``time`` module whose ``monotonic()`` a test moves forward by hand."""

    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        """
        Return the fake time.

        :returns: Seconds, as ``time.monotonic()`` does.
        """
        return self.now


def make_client(fake_redis: MagicMock, open_seconds: float = OPEN_SECONDS) -> CircuitBreakerClient:
    """
    Return a CircuitBreakerClient whose connection is a fake.

    :param fake_redis: The redis-py client that the commands use.
    :param open_seconds: The breaker's interval.
    :returns: The client.
    """
    backend = MagicMock()
    backend.default_timeout = 300
    params = {"OPTIONS": {"CIRCUIT_BREAKER_SECONDS": open_seconds}}
    cache_client = CircuitBreakerClient(LOCATION, params, backend)
    cache_client._clients[0] = fake_redis  # pylint: disable=protected-access
    return cache_client


def unreachable_redis() -> MagicMock:
    """
    Return a fake redis-py client whose commands time out, as while Redis drops packets.

    :returns: The fake.
    """
    fake_redis = MagicMock()
    fake_redis.get.side_effect = RedisTimeoutError("Timeout reading from socket")
    fake_redis.set.side_effect = RedisTimeoutError("Timeout reading from socket")
    return fake_redis


class TestCircuitBreakerHelpers(SmarterTestBase):
    """Test the functions that classify errors and name servers."""

    def setUp(self) -> None:
        super().setUp()
        reset_breakers()

    def tearDown(self) -> None:
        reset_breakers()
        super().tearDown()

    def test_server_name_has_no_credentials_or_database(self):
        """A server is named by its host and port, never by its url, which holds a password."""
        self.assertEqual(server_name(LOCATION), "redis.circuit-breaker.test:6379")
        self.assertEqual(server_name("redis://redis.circuit-breaker.test/1"), "redis.circuit-breaker.test")
        self.assertEqual(server_name("unix:///var/run/redis.sock"), "/var/run/redis.sock")

    def test_default_and_sessions_share_a_breaker(self):
        """The default and sessions caches are two databases of one server, so they share its breaker."""
        sessions_location = LOCATION.replace("/1", "/2")
        default_breaker = get_breaker(LOCATION, OPEN_SECONDS)
        sessions_breaker = get_breaker(sessions_location, OPEN_SECONDS)
        self.assertIs(default_breaker, sessions_breaker)

    def test_is_unreachable(self):
        """Connection errors and timeouts mean Redis can't be reached; errors that Redis answers with don't."""
        self.assertTrue(is_unreachable(RedisConnectionError("refused")))
        self.assertTrue(is_unreachable(RedisTimeoutError("timeout")))
        self.assertTrue(is_unreachable(TimeoutError("socket timeout")))
        self.assertTrue(is_unreachable(circuit_open_error()))
        self.assertFalse(is_unreachable(ResponseError("WRONGTYPE")))
        self.assertFalse(is_unreachable(ValueError("not a cache error")))

        answered = ConnectionInterrupted(connection=None)
        answered.__cause__ = ResponseError("NOPERM")
        self.assertFalse(is_unreachable(answered))
        self.assertFalse(is_unreachable(ConnectionInterrupted(connection=None)))

    def test_is_unreachable_follows_the_causes(self):
        """Kombu's OperationalError, which Celery raises when it can't publish, counts, as does a wrapped timeout."""
        self.assertTrue(is_unreachable(KombuOperationalError("Error 111 connecting")))
        wrapped = ValueError("a library's own error")
        wrapped.__cause__ = RedisTimeoutError("Timeout reading from socket")
        self.assertTrue(is_unreachable(wrapped))

        endless = ValueError("its own cause")
        endless.__cause__ = endless
        self.assertFalse(is_unreachable(endless))

    def test_circuit_open_error_is_a_cache_error(self):
        """The fail-fast error, and the cause that django-redis's cache re-raises, are both CACHE_EXCEPTIONS."""
        error = circuit_open_error()
        self.assertIsInstance(error, CACHE_EXCEPTIONS)
        self.assertIsInstance(error.__cause__, CACHE_EXCEPTIONS)

    def test_every_command_is_guarded(self):
        """Each public DefaultClient method is a guarded command, a deliberately unguarded one, or a helper."""
        public_methods = []
        for name, _ in inspect.getmembers(DefaultClient, inspect.isfunction):
            if not name.startswith("_"):
                public_methods.append(name)
        known = set(GUARDED_COMMANDS) | set(UNGUARDED_COMMANDS) | set(CLIENT_HELPERS)
        unknown = sorted(set(public_methods) - known)
        self.assertEqual(unknown, [], "a new django-redis command: add it to GUARDED_COMMANDS or UNGUARDED_COMMANDS")
        for name in GUARDED_COMMANDS:
            command = getattr(CircuitBreakerClient, name)
            original = getattr(DefaultClient, name)
            self.assertIsNot(command, original, name)
            self.assertIs(command.__wrapped__, original, name)

    def test_settings_use_the_breaker(self):
        """Both caches use CircuitBreakerClient, with the interval of CACHE_CIRCUIT_BREAKER_SECONDS."""
        caches: dict[str, dict] = settings.CACHES
        for alias in ("default", "sessions"):
            options = caches[alias]["OPTIONS"]
            self.assertEqual(options["CLIENT_CLASS"], "smarter.lib.cache.client.CircuitBreakerClient", alias)
            self.assertEqual(options["CIRCUIT_BREAKER_SECONDS"], settings.CACHE_CIRCUIT_BREAKER_SECONDS, alias)


class TestCircuitBreaker(SmarterTestBase):
    """Test the breaker's states: closed, open, half open."""

    def setUp(self) -> None:
        super().setUp()
        self.clock = FakeClock()
        self.clock_patch = patch.object(client_module, "time", self.clock)
        self.clock_patch.start()
        self.breaker = CircuitBreaker("redis.circuit-breaker.test:6379", OPEN_SECONDS)

    def tearDown(self) -> None:
        self.clock_patch.stop()
        super().tearDown()

    def test_closed_allows_every_command(self):
        """A closed breaker lets every command through."""
        self.assertFalse(self.breaker.is_open)
        self.assertTrue(self.breaker.allow())
        self.assertTrue(self.breaker.allow())

    def test_failure_opens_it_with_one_line(self):
        """The first failure opens the breaker and logs one warning, without the password."""
        with self.assertLogs(MODULE, level="WARNING") as logs:
            self.breaker.record_failure(RedisTimeoutError("Timeout connecting to server"))
        self.assertTrue(self.breaker.is_open)
        self.assertEqual(len(logs.output), 1)
        self.assertIn("redis.circuit-breaker.test:6379", logs.output[0])
        self.assertIn("Timeout connecting to server", logs.output[0])
        self.assertFalse(self.breaker.allow())

    def test_one_trial_after_the_interval(self):
        """After the interval, exactly one command may try Redis."""
        self.breaker.record_failure(RedisTimeoutError("timeout"))
        self.clock.now += OPEN_SECONDS - 0.1
        self.assertFalse(self.breaker.allow())
        self.clock.now += 0.2
        self.assertTrue(self.breaker.allow())
        self.assertFalse(self.breaker.allow())

    def test_trial_success_closes_it_with_one_line(self):
        """A successful trial closes the breaker and logs one line."""
        self.breaker.record_failure(RedisTimeoutError("timeout"))
        self.clock.now += OPEN_SECONDS
        self.assertTrue(self.breaker.allow())
        with self.assertLogs(MODULE, level="INFO") as logs:
            self.breaker.record_success()
        self.assertFalse(self.breaker.is_open)
        self.assertEqual(len(logs.output), 1)
        self.assertIn("answers again after 5.0 seconds", logs.output[0])
        self.assertTrue(self.breaker.allow())

    def test_trial_failure_keeps_it_open_quietly(self):
        """A failed trial keeps the breaker open for another interval, with no second warning."""
        self.breaker.record_failure(RedisTimeoutError("timeout"))
        self.clock.now += OPEN_SECONDS
        self.assertTrue(self.breaker.allow())
        with patch.object(client_module.logger, "warning") as warning:
            self.breaker.record_failure(RedisTimeoutError("timeout"))
        warning.assert_not_called()
        self.assertFalse(self.breaker.allow())
        self.clock.now += OPEN_SECONDS
        self.assertTrue(self.breaker.allow())

    def test_no_verdict_frees_the_trial(self):
        """A trial that ends without news about Redis lets the next command try."""
        self.breaker.record_failure(RedisTimeoutError("timeout"))
        self.clock.now += OPEN_SECONDS
        self.assertTrue(self.breaker.allow())
        self.breaker.record_no_verdict()
        self.assertTrue(self.breaker.is_open)
        self.assertTrue(self.breaker.allow())

    def test_call(self):
        """Call() runs a command while closed, records how it failed, and raises the open error while open."""
        self.assertEqual(self.breaker.call(lambda: "ok", circuit_open_error), "ok")

        def times_out() -> str:
            raise RedisTimeoutError("timeout")

        with self.assertLogs(MODULE, level="WARNING"):
            with self.assertRaises(RedisTimeoutError):
                self.breaker.call(times_out, circuit_open_error)
        self.assertTrue(self.breaker.is_open)
        with self.assertRaises(ConnectionInterrupted):
            self.breaker.call(lambda: "never", circuit_open_error)

    def test_success_while_closed_logs_nothing(self):
        """Successes while the breaker is closed log nothing."""
        with patch.object(client_module.logger, "info") as info:
            self.breaker.record_success()
        info.assert_not_called()


class TestCircuitBreakerClient(SmarterTestBase):
    """Test that the client's commands go through the breaker."""

    def setUp(self) -> None:
        super().setUp()
        reset_breakers()
        self.clock = FakeClock()
        self.clock_patch = patch.object(client_module, "time", self.clock)
        self.clock_patch.start()

    def tearDown(self) -> None:
        self.clock_patch.stop()
        reset_breakers()
        super().tearDown()

    def test_open_breaker_fails_fast(self):
        """After one command times out, the next ones raise at once, without touching the connection."""
        fake_redis = unreachable_redis()
        cache_client = make_client(fake_redis)

        with self.assertLogs(MODULE, level="WARNING"):
            with self.assertRaises(ConnectionInterrupted):
                cache_client.get("a")
        self.assertEqual(fake_redis.get.call_count, 1)

        for _ in range(3):
            with self.assertRaises(ConnectionInterrupted) as raised:
                cache_client.get("a")
            self.assertIsInstance(raised.exception.__cause__, RedisConnectionError)
        with self.assertRaises(ConnectionInterrupted):
            cache_client.set("a", 1)
        self.assertEqual(fake_redis.get.call_count, 1)
        fake_redis.set.assert_not_called()

    def test_trial_success_resumes_caching(self):
        """After the interval, one command reaches Redis, and its success closes the breaker."""
        fake_redis = unreachable_redis()
        cache_client = make_client(fake_redis)
        with self.assertLogs(MODULE, level="WARNING"):
            with self.assertRaises(ConnectionInterrupted):
                cache_client.get("a")

        fake_redis.get.side_effect = None
        fake_redis.get.return_value = None
        self.clock.now += OPEN_SECONDS
        with self.assertLogs(MODULE, level="INFO"):
            self.assertIsNone(cache_client.get("a"))
        self.assertFalse(cache_client.breaker.is_open)
        self.assertIsNone(cache_client.get("b"))
        self.assertEqual(fake_redis.get.call_count, 3)

    def test_nested_command_is_part_of_the_trial(self):
        """Add() calls set(): during a trial, the inner set() isn't refused as a second trial."""
        fake_redis = unreachable_redis()
        cache_client = make_client(fake_redis)
        with self.assertLogs(MODULE, level="WARNING"):
            with self.assertRaises(ConnectionInterrupted):
                cache_client.get("a")

        fake_redis.set.side_effect = None
        fake_redis.set.return_value = True
        self.clock.now += OPEN_SECONDS
        with self.assertLogs(MODULE, level="INFO"):
            self.assertTrue(cache_client.add("a", 1))
        fake_redis.set.assert_called_once()
        self.assertFalse(cache_client.breaker.is_open)

    def test_response_error_does_not_open_it(self):
        """An error that Redis answered with means that it can be reached: the breaker stays closed."""
        fake_redis = MagicMock()
        fake_redis.get.side_effect = ResponseError("WRONGTYPE")
        cache_client = make_client(fake_redis)
        for _ in range(2):
            with self.assertRaises(ConnectionInterrupted):
                cache_client.get("a")
        self.assertEqual(fake_redis.get.call_count, 2)
        self.assertFalse(cache_client.breaker.is_open)

    def test_error_before_sending_frees_the_trial(self):
        """A trial that fails before reaching Redis, e.g. on a value that can't be pickled, frees the trial."""
        fake_redis = unreachable_redis()
        cache_client = make_client(fake_redis)
        with self.assertLogs(MODULE, level="WARNING"):
            with self.assertRaises(ConnectionInterrupted):
                cache_client.get("a")

        self.clock.now += OPEN_SECONDS
        with patch.object(DefaultClient, "encode", side_effect=TypeError("can't pickle")):
            with self.assertRaises(TypeError):
                cache_client.set("a", object())
        self.assertTrue(cache_client.breaker.is_open)
        self.assertTrue(cache_client.breaker.allow())

    def test_clients_of_one_server_share_its_breaker(self):
        """A client of each thread (Django gives each thread its own) sees the breaker another one opened."""
        first_redis = unreachable_redis()
        first_client = make_client(first_redis)
        second_redis = MagicMock()
        second_client = make_client(second_redis)
        with self.assertLogs(MODULE, level="WARNING"):
            with self.assertRaises(ConnectionInterrupted):
                first_client.get("a")
        with self.assertRaises(ConnectionInterrupted):
            second_client.get("a")
        second_redis.get.assert_not_called()


class TestCircuitBreakerCache(SmarterTestBase):
    """Test the breaker through django-redis's cache, against a port where nothing listens."""

    def setUp(self) -> None:
        super().setUp()
        reset_breakers()

    def tearDown(self) -> None:
        reset_breakers()
        super().tearDown()

    def test_refused_connection_then_fail_fast(self):
        """The cache raises a CACHE_EXCEPTIONS error both times, and the second never opens a connection."""
        options = {
            "CLIENT_CLASS": "smarter.lib.cache.client.CircuitBreakerClient",
            "CIRCUIT_BREAKER_SECONDS": 60,
            "SOCKET_CONNECT_TIMEOUT": 1,
            "SOCKET_TIMEOUT": 1,
        }
        cache = RedisCache("redis://127.0.0.1:1/1", {"OPTIONS": options})

        with self.assertLogs(MODULE, level="WARNING"):
            with self.assertRaises(CACHE_EXCEPTIONS):
                cache.get("a")

        started = time.monotonic()
        with patch("redis.connection.Connection.connect") as connect:
            with self.assertRaises(CACHE_EXCEPTIONS) as raised:
                cache.get("a")
        elapsed = time.monotonic() - started
        connect.assert_not_called()
        self.assertIn("circuit breaker is open", str(raised.exception))
        self.assertLess(elapsed, 0.5)
