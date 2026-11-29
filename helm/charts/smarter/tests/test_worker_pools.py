"""
Each Celery worker's pool and concurrency are chart values (issue #1118).

prefork, the default, runs each task in a process of its own. threads runs them in threads of one process, which uses
less memory. The Extension worker is always prefork: each Extension call needs a process of its own.
"""

import re
import unittest

from chart_render import needs_helm, render, workloads

POOL = re.compile(r'"--pool=(\w+)", "--concurrency=(\d+)"')
"""The pool and the concurrency in a worker's command."""


def pool_of(values: dict, workload: str) -> tuple[str, int]:
    """
    Render the chart, and return a worker's pool and concurrency.

    :param values: The chart's values.
    :param workload: The worker's Deployment's name, e.g. ``smarter-worker``.
    :returns: Its pool and its concurrency.
    """
    documents = render(values)
    deployment = workloads(documents)[workload]
    match = POOL.search(deployment)
    if match is None:
        raise AssertionError(f"{workload}'s command has no --pool and --concurrency.")
    return match.group(1), int(match.group(2))


@needs_helm
class TestWorkerPools(unittest.TestCase):
    """The workers keep their pools and concurrencies by default, and each can be changed on its own."""

    def test_defaults(self):
        """By default the tool worker uses threads, and the other workers are prefork, with the concurrency they had."""
        values = {"workerTools": {"enabled": True}}
        expected = {
            "smarter-worker": ("prefork", 5),
            "smarter-worker-infrastructure": ("prefork", 4),
            "smarter-worker-tools": ("threads", 4),
        }
        for workload, pool in expected.items():
            with self.subTest(worker=workload):
                self.assertEqual(pool_of(values, workload), pool)

    def test_each_worker_has_its_own_values(self):
        """Each worker's pool and concurrency come from its own values."""
        values = {
            "worker": {"pool": "threads", "concurrency": 8},
            "workerInfrastructure": {"pool": "threads", "concurrency": 6},
            "workerTools": {"enabled": True, "pool": "prefork", "concurrency": 10},
        }
        expected = {
            "smarter-worker": ("threads", 8),
            "smarter-worker-infrastructure": ("threads", 6),
            "smarter-worker-tools": ("prefork", 10),
        }
        for workload, pool in expected.items():
            with self.subTest(worker=workload):
                self.assertEqual(pool_of(values, workload), pool)

    def test_the_extension_worker_stays_prefork(self):
        """The Extension worker forks a process for each call, though the tool worker uses threads."""
        values = {"workerTools": {"enabled": True}}
        documents = render(values)
        deployment = workloads(documents)["smarter-worker-extensions"]
        self.assertNotIn("--pool=threads", deployment)
        self.assertIn('"--max-tasks-per-child=1"', deployment)
