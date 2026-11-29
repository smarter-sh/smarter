"""Test cases for smarter.lib.celery_conf.publish, queueing a task through the broker's circuit breaker (#1096)."""

from unittest.mock import MagicMock

from django.conf import settings
from kombu.exceptions import OperationalError as KombuOperationalError
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from smarter.lib.cache.client import get_breaker, reset_breakers, server_name
from smarter.lib.celery_conf.publish import (
    broker_breaker,
    broker_open_error,
    delay_through_breaker,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

MODULE = "smarter.lib.cache.client"


def unreachable_broker_error() -> KombuOperationalError:
    """
    Return the error that Celery raises when a publish times out, as kombu wraps redis-py's.

    :returns: The error.
    """
    cause = RedisTimeoutError("Timeout reading from socket")
    error = KombuOperationalError(str(cause))
    error.__cause__ = cause
    return error


class TestDelayThroughBreaker(SmarterTestBase):
    """Test that a task is queued through the breaker of the broker's Redis server."""

    def setUp(self) -> None:
        super().setUp()
        reset_breakers()

    def tearDown(self) -> None:
        reset_breakers()
        super().tearDown()

    def test_the_broker_and_the_cache_share_a_breaker(self):
        """The broker's breaker is its server's, which the cache shares when it uses the same server."""
        breaker = broker_breaker()
        self.assertEqual(breaker.name, server_name(settings.CELERY_BROKER_URL))
        self.assertNotIn("@", breaker.name)
        cache_location = str(settings.CACHES["default"]["LOCATION"])
        if server_name(cache_location) == breaker.name:
            self.assertIs(get_breaker(cache_location, settings.CACHE_CIRCUIT_BREAKER_SECONDS), breaker)

    def test_queues_the_task(self):
        """While the breaker is closed, the task is queued with its arguments."""
        task = MagicMock()
        result = delay_through_breaker(task, "payload", key="value")
        task.delay.assert_called_once_with("payload", key="value")
        self.assertIs(result, task.delay.return_value)
        self.assertFalse(broker_breaker().is_open)

    def test_an_unreachable_broker_opens_the_breaker(self):
        """A publish that can't reach Redis opens the breaker; the next one fails at once, without trying."""
        task = MagicMock()
        task.delay.side_effect = unreachable_broker_error()
        with self.assertLogs(MODULE, level="WARNING"):
            with self.assertRaises(KombuOperationalError):
                delay_through_breaker(task, "payload")
        self.assertTrue(broker_breaker().is_open)

        with self.assertRaises(KombuOperationalError) as raised:
            delay_through_breaker(task, "payload")
        self.assertIn("circuit breaker is open", str(raised.exception))
        self.assertEqual(task.delay.call_count, 1)

    def test_another_error_is_no_verdict(self):
        """A publish that fails for another reason, e.g. an argument that can't be serialized, leaves it closed."""
        task = MagicMock()
        task.delay.side_effect = TypeError("not JSON serializable")
        with self.assertRaises(TypeError):
            delay_through_breaker(task, object())
        self.assertFalse(broker_breaker().is_open)

    def test_broker_open_error(self):
        """The fail-fast error is Celery's own error for an unreachable broker, caused by redis-py's."""
        error = broker_open_error()
        self.assertIsInstance(error, KombuOperationalError)
        self.assertIsInstance(error.__cause__, RedisConnectionError)
