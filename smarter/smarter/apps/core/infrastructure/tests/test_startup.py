"""
Test :mod:`smarter.apps.core.infrastructure.startup`.

Nothing reaches the cluster, the internet or the instance metadata service: the ``infrastructure`` facade is replaced
with fakes, so ``kubectl`` never runs, and connections are simulated with :func:`fake_can_connect`. The database, cache
and Redis ACL tests use the test stack's own database and Redis.
"""

import os
import uuid
from contextlib import ExitStack
from types import SimpleNamespace
from typing import Optional
from unittest.mock import MagicMock, Mock, PropertyMock, patch

from cache_results import cache_results
from django.conf import settings
from django.db import OperationalError
from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import NoPermissionError

from smarter.apps.backoffice.llmtool.runner.encryption import (
    CALL_KEY_PREFIX,
    call_key_name,
)
from smarter.apps.core.infrastructure.services import (
    InMemoryKubernetesService,
    KubectlKubernetesService,
)
from smarter.apps.core.infrastructure.startup import (
    INSTANCE_METADATA_SERVICE,
    INTERNET_HOST,
    TOOL_WORKER_CHECKS,
    WEB_SERVER_CHECKS,
    WORKER_CHECKS,
    can_connect,
    check_broker,
    check_cache,
    check_database,
    check_kubernetes,
    check_tool_worker_isolation,
    check_tool_worker_redis,
    credential_variables,
    error_description,
    kubernetes_credentials,
    kubernetes_problem,
    log_tool_worker_readiness,
    redis_client,
    run_startup_checks,
    run_worker_startup_checks,
    tool_worker_forbidden_targets,
    tool_worker_redis_breaches,
    tool_worker_redis_probes,
)
from smarter.common.conf import smarter_settings
from smarter.common.conf.settings import Settings
from smarter.common.conf.settings.cache import (
    RedisAclUsers,
)
from smarter.common.utils.redis_url import redis_server_url
from smarter.lib import json
from smarter.lib.celery_conf import worker_starting
from smarter.lib.unittest.base_classes import SmarterTestBase

MODULE = "smarter.apps.core.infrastructure.startup"

KUBERNETES_API = ("10.100.0.1", 443)
"""The Kubernetes api's address in a fake pod's environment."""

POD_ENVIRONMENT = {
    "KUBERNETES_SERVICE_HOST": KUBERNETES_API[0],
    "KUBERNETES_SERVICE_PORT": str(KUBERNETES_API[1]),
    "DJANGO_CELERY_BROKER_URL": "redis://:not-a-credential-name@smarter-redis:6379/0",
}
"""The tool worker's environment in a pod, as the Helm chart gives it: no credential's name."""


def kubectl_service(ready: bool, configured: bool, reason: Optional[str] = None) -> Mock:
    """
    Return a mock of ``KubectlKubernetesService``, which passes ``isinstance()`` and never runs ``kubectl``.

    :param ready: The value of its ``ready``.
    :param configured: The value of its ``configured``.
    :param reason: The value of its ``namespace_unverified_reason``.
    :returns: The mock.
    """
    service = Mock(spec=KubectlKubernetesService)
    service.ready = ready
    service.configured = configured
    service.namespace_unverified_reason = reason
    service.provider_name = "aws"
    return service


def fake_can_connect(reachable: set[tuple[str, int]]):
    """
    Return a replacement for ``can_connect()`` that opens no connection.

    :param reachable: The host and port of each address that can be reached.
    :returns: The replacement.
    """

    def connect(host: str, port: int, timeout: float = 0.0) -> bool:
        return (host, port) in reachable

    return connect


class TestCheckKubernetes(SmarterTestBase):
    """
    Test the startup check that reports whether the server can use its Kubernetes cluster.

    If the cluster is ready, the check logs which credentials it uses. Otherwise it logs a warning that names the cause
    and what to verify: the kubeconfig, the credentials or the namespace. The Kubernetes service is a mock from
    :func:`kubectl_service`, or the in-memory service, and :meth:`check` installs it.
    """

    def check(self, kubernetes, in_cluster: bool = False) -> bool:
        """
        Run ``check_kubernetes()`` with this Kubernetes service.

        :param kubernetes: The service that the facade returns.
        :param in_cluster: Whether the process runs in a pod with a ServiceAccount token.
        :returns: The result of the check.
        """
        facade = SimpleNamespace(kubernetes=kubernetes)
        server = None
        if in_cluster:
            server = "https://10.0.0.1:443"
        with (
            patch(f"{MODULE}.in_cluster_server", return_value=server),
            patch(f"{MODULE}.infrastructure", facade),
        ):
            result = check_kubernetes()
        return result

    def test_ready_in_a_pod(self):
        """A ready cluster is logged as info, with the ServiceAccount and the namespace."""
        with self.assertLogs(MODULE, level="INFO") as captured:
            self.assertTrue(self.check(kubectl_service(ready=True, configured=True), in_cluster=True))
        record = captured.records[0]
        self.assertEqual(record.levelname, "INFO")
        self.assertIn("the pod's ServiceAccount", record.getMessage())
        self.assertIn(smarter_settings.environment_namespace, record.getMessage())

    def test_not_configured(self):
        """If the kubeconfig could not be written, a warning recommends checking the cloud credentials."""
        with self.assertLogs(MODULE, level="WARNING") as captured:
            self.assertFalse(self.check(kubectl_service(ready=False, configured=False)))
        message = captured.records[0].getMessage()
        self.assertIn("could not write the kubeconfig", message)
        self.assertIn("Check the cloud credentials", message)

    def test_namespace_missing(self):
        """If the namespace cannot be read, a warning names it and the permissions to check."""
        with self.assertLogs(MODULE, level="WARNING") as captured:
            self.assertFalse(self.check(kubectl_service(ready=False, configured=True), in_cluster=True))
        message = captured.records[0].getMessage()
        self.assertIn(smarter_settings.environment_namespace, message)
        self.assertIn("the pod's ServiceAccount is not allowed to read it", message)
        self.assertIn("ClusterRole", message)

    def test_refused_credentials(self):
        """A cause that ``kubectl`` reported is in the warning, instead of a missing namespace (#1105)."""
        reason = "the cluster refused kubectl's credentials (Unauthorized), so it could not read the namespace x"
        with self.assertLogs(MODULE, level="WARNING") as captured:
            self.assertFalse(self.check(kubectl_service(ready=False, configured=True, reason=reason), in_cluster=True))
        message = captured.records[0].getMessage()
        self.assertIn(reason, message)
        self.assertIn("kubectl authenticates with the pod's ServiceAccount", message)
        self.assertNotIn("does not exist", message)

    def test_not_configured_is_read_once(self):
        """``configured`` is read once, because each read tries to write the kubeconfig, and ``ready`` is not read."""
        kubernetes = Mock(spec=KubectlKubernetesService)
        kubernetes.provider_name = "aws"
        configured = PropertyMock(return_value=False)
        ready = PropertyMock(return_value=False)
        type(kubernetes).configured = configured
        type(kubernetes).ready = ready
        with self.assertLogs(MODULE, level="WARNING"):
            self.assertFalse(self.check(kubernetes))
        configured.assert_called_once_with()
        ready.assert_not_called()

    def test_other_service_not_ready(self):
        """A service that does not use ``kubectl``, e.g. the in-memory one, is named by its provider."""
        with self.assertLogs(MODULE, level="WARNING") as captured:
            self.assertFalse(self.check(InMemoryKubernetesService(ready=False)))
        self.assertIn("memory Kubernetes service is not ready", captured.records[0].getMessage())

    def test_other_service_ready(self):
        """The in-memory service is logged as info if it is ready."""
        with self.assertLogs(MODULE, level="INFO"):
            self.assertTrue(self.check(InMemoryKubernetesService(ready=True)))

    def test_kubernetes_credentials(self):
        """The credentials are the pod's ServiceAccount in a pod, and the kubeconfig elsewhere."""
        with patch(f"{MODULE}.in_cluster_server", return_value="https://10.0.0.1:443"):
            self.assertEqual(kubernetes_credentials(), "the pod's ServiceAccount")
        with patch(f"{MODULE}.in_cluster_server", return_value=None):
            self.assertEqual(kubernetes_credentials(), "the kubeconfig")

    def test_kubernetes_problem(self):
        """The problem is the kubeconfig if ``kubectl`` is not configured, and otherwise the namespace."""
        not_configured = kubernetes_problem(False, "the kubeconfig", "smarter-local")
        self.assertIn("could not write the kubeconfig", not_configured)
        no_namespace = kubernetes_problem(True, "the kubeconfig", "smarter-local")
        self.assertIn("the namespace smarter-local does not exist", no_namespace)
        forbidden = kubernetes_problem(True, "the kubeconfig", "smarter-local", "it is forbidden")
        self.assertTrue(forbidden.startswith("it is forbidden. kubectl authenticates with the kubeconfig."))


class TestDependencyChecks(SmarterTestBase):
    """
    Test the startup checks of the database, the cache and the message broker.

    Each check logs that its dependency can be reached, or a warning that describes the error, and never logs a
    password. The checks that succeed use the real database and Redis of the test stack, except that the broker's
    connection is a mock. Failures are simulated with patches.
    """

    def test_database(self):
        """The test stack's database is reachable, and its password is not logged."""
        with self.assertLogs(MODULE, level="INFO") as captured:
            self.assertTrue(check_database())
        message = captured.records[0].getMessage()
        self.assertIn("is reachable", message)
        self.assertNotIn(str(smarter_settings.subsystem_sql_password), message)

    def test_database_unreachable(self):
        """A warning contains the database error's code, but not its message, which names hosts and users."""
        error = OperationalError(2003, "Can't connect to MySQL server on 'private-host'")
        with patch(f"{MODULE}.connection.cursor", side_effect=error):
            with self.assertLogs(MODULE, level="WARNING") as captured:
                self.assertFalse(check_database())
        message = captured.records[0].getMessage()
        self.assertIn("OperationalError 2003", message)
        self.assertNotIn("private-host", message)

    def test_cache(self):
        """The test stack's Redis stores and returns a value, and its password is masked in the log."""
        with self.assertLogs(MODULE, level="INFO") as captured:
            self.assertTrue(check_cache())
        message = captured.records[0].getMessage()
        self.assertIn("is reachable", message)
        self.assertNotIn(":smarter@", message)

    def test_cache_unreachable(self):
        """A cache that raises an error is logged as a warning."""
        with patch(f"{MODULE}.lazy_cache.set", side_effect=ConnectionError("refused")):
            with self.assertLogs(MODULE, level="WARNING") as captured:
                self.assertFalse(check_cache())
        self.assertIn("ConnectionError", captured.records[0].getMessage())

    def test_cache_loses_the_value(self):
        """A cache that does not return the stored value, e.g. a dummy backend, is logged as a warning."""
        with (
            patch(f"{MODULE}.lazy_cache.set"),
            patch(f"{MODULE}.lazy_cache.get", return_value=None),
        ):
            with self.assertLogs(MODULE, level="WARNING") as captured:
                self.assertFalse(check_cache())
        self.assertIn("did not return the value", captured.records[0].getMessage())

    def test_broker(self):
        """A broker that can be reached is logged with its password masked."""
        broker = MagicMock()
        with patch("smarter.lib.celery_conf.APP.connection_for_write", return_value=broker):
            with self.assertLogs(MODULE, level="INFO") as captured:
                self.assertTrue(check_broker())
        broker.__enter__.return_value.ensure_connection.assert_called_once()
        self.assertNotIn(":smarter@", captured.records[0].getMessage())

    def test_broker_unreachable(self):
        """If the broker cannot be reached, a warning states that tasks cannot be sent."""
        with patch("smarter.lib.celery_conf.APP.connection_for_write", side_effect=ConnectionError("refused")):
            with self.assertLogs(MODULE, level="WARNING") as captured:
                self.assertFalse(check_broker())
        self.assertIn("Tasks can't be sent", captured.records[0].getMessage())


class TestToolWorkerIsolation(SmarterTestBase):
    """
    Test the startup check that verifies that the tool worker is isolated from the platform.

    The tool worker runs code that other people supply, so it must have no credentials, no Kubernetes token, and no
    access to the Kubernetes API or to the metadata service that provides the node's AWS role (ADR-038). The check logs
    an error for each of these that it finds. The environment is replaced, and connections are simulated with
    :func:`fake_can_connect`: see :meth:`check`.
    """

    def check(self, environment: dict[str, str], reachable: set[tuple[str, int]], token: bool = False) -> bool:
        """
        Run ``check_tool_worker_isolation()`` in this environment.

        :param environment: The complete environment of the process.
        :param reachable: The addresses that can be reached.
        :param token: Whether a ServiceAccount token is mounted.
        :returns: The result of the check.
        """
        server = None
        if token:
            server = "https://10.100.0.1:443"
        with (
            patch.dict(os.environ, environment, clear=True),
            patch(f"{MODULE}.can_connect", side_effect=fake_can_connect(reachable)),
            patch(f"{MODULE}.in_cluster_server", return_value=server),
        ):
            result = check_tool_worker_isolation()
        return result

    def test_not_in_a_pod(self):
        """Outside a pod there are no network policies, so nothing is checked and no connection is attempted."""
        with patch(f"{MODULE}.can_connect") as connect:
            with self.assertLogs(MODULE, level="INFO") as captured:
                self.assertTrue(self.check({}, set()))
        connect.assert_not_called()
        self.assertIn("not checked outside Kubernetes", captured.records[0].getMessage())

    def test_isolated(self):
        """If only the internet can be reached, each absent capability is confirmed on its own line."""
        with self.assertLogs(MODULE, level="INFO") as captured:
            self.assertTrue(self.check(POD_ENVIRONMENT, {INTERNET_HOST}))
        levels = {record.levelname for record in captured.records}
        self.assertEqual(levels, {"INFO"})
        messages = [record.getMessage() for record in captured.records]
        expected = [
            "ADR-038 confirmed: the tool worker's environment has no credentials",
            "ADR-038 confirmed: the tool worker has no Kubernetes ServiceAccount token.",
            "ADR-038 confirmed: the tool worker can't reach the instance metadata service (169.254.169.254:80).",
            "ADR-038 confirmed: the tool worker can't reach the Kubernetes api (10.100.0.1:443).",
            "The tool worker reaches the internet (example.com:443)",
            "The tool worker is isolated: every capability that ADR-038 removes is confirmed absent.",
        ]
        self.assertEqual(len(messages), len(expected))
        for message, start in zip(messages, expected):
            self.assertIn(start, message)

    def test_a_breach_is_summed_up(self):
        """After a violation, the last line states that the tool worker is not isolated."""
        with self.assertLogs(MODULE, level="ERROR") as captured:
            self.assertFalse(self.check(POD_ENVIRONMENT, {INTERNET_HOST, INSTANCE_METADATA_SERVICE}))
        self.assertIn("is NOT isolated", captured.records[-1].getMessage())

    def test_reaches_the_metadata_service(self):
        """Access to the instance metadata service, which provides the node's role, is logged as an error."""
        reachable = {INTERNET_HOST, INSTANCE_METADATA_SERVICE}
        with self.assertLogs(MODULE, level="ERROR") as captured:
            self.assertFalse(self.check(POD_ENVIRONMENT, reachable))
        message = captured.records[0].getMessage()
        self.assertIn("the instance metadata service", message)
        self.assertIn("smarter-tools-egress", message)

    def test_reaches_the_kubernetes_api(self):
        """Access to the Kubernetes API is logged as an error."""
        reachable = {INTERNET_HOST, KUBERNETES_API}
        with self.assertLogs(MODULE, level="ERROR") as captured:
            self.assertFalse(self.check(POD_ENVIRONMENT, reachable))
        self.assertIn("the Kubernetes api", captured.records[0].getMessage())

    def test_has_credentials(self):
        """A credential in the environment is logged as an error, with the variable's name but not its value."""
        environment = {**POD_ENVIRONMENT, "SMARTER_SUBSYSTEM_SQL_PASSWORD": "value-that-must-not-be-logged"}
        with self.assertLogs(MODULE, level="ERROR") as captured:
            self.assertFalse(self.check(environment, {INTERNET_HOST}))
        message = captured.records[0].getMessage()
        self.assertIn("SMARTER_SUBSYSTEM_SQL_PASSWORD", message)
        self.assertNotIn("value-that-must-not-be-logged", message)

    def test_has_a_service_account_token(self):
        """A mounted ServiceAccount token is logged as an error."""
        with self.assertLogs(MODULE, level="ERROR") as captured:
            self.assertFalse(self.check(POD_ENVIRONMENT, {INTERNET_HOST}, token=True))
        self.assertIn("automountServiceAccountToken", captured.records[0].getMessage())

    def test_no_internet(self):
        """Without the internet, a warning is logged, but the tool worker is still isolated."""
        with self.assertLogs(MODULE, level="WARNING") as captured:
            self.assertTrue(self.check(POD_ENVIRONMENT, set()))
        self.assertIn("can't reach the internet", captured.records[0].getMessage())

    def test_forbidden_targets(self):
        """The Kubernetes API is checked only in a pod, whose environment contains its address."""
        with patch.dict(os.environ, POD_ENVIRONMENT, clear=True):
            targets = tool_worker_forbidden_targets()
        addresses = [(host, port) for _, host, port in targets]
        self.assertEqual(addresses, [INSTANCE_METADATA_SERVICE, KUBERNETES_API])
        with patch.dict(os.environ, {}, clear=True):
            targets = tool_worker_forbidden_targets()
        self.assertEqual(len(targets), 1)

    def test_credential_variables(self):
        """Credentials are recognized by name, except for empty variables and those of the worker's own Redis user."""
        environment = {
            **POD_ENVIRONMENT,
            "AWS_ACCESS_KEY_ID": "x",
            "AWS_WEB_IDENTITY_TOKEN_FILE": "/var/run/token",
            "SMARTER_APP_PROVIDER_OPENAI_API_KEY": "x",
            "DJANGO_SECRET_KEY": "",
            "SMARTER_DEBUG_MODE": "false",
            # its own Redis user's password, which it needs.
            "SMARTER_SUBSYSTEM_REDIS_PASSWORD": "x",
        }
        with patch.dict(os.environ, environment, clear=True):
            names = credential_variables()
        expected = ["AWS_ACCESS_KEY_ID", "AWS_WEB_IDENTITY_TOKEN_FILE", "SMARTER_APP_PROVIDER_OPENAI_API_KEY"]
        self.assertEqual(names, expected)


class TestRunStartupChecks(SmarterTestBase):
    """
    Test the function that runs a list of startup checks when a server starts.

    Only the first of the server's processes runs the checks, so that the results are logged once. A check that raises
    an exception counts as failed, and never prevents the server from starting. In the unit tests, the function runs
    nothing, so :meth:`run_checks` patches that condition.
    """

    def run_checks(self, checks, first: bool = True) -> dict[str, bool]:
        """
        Run checks as a server's process would, outside the unit tests.

        :param checks: The checks.
        :param first: Whether this is the first process of its server.
        :returns: The result of each check, by name.
        """
        with (
            patch(f"{MODULE}.running_unit_tests", return_value=False),
            patch(f"{MODULE}.is_first_worker", return_value=first),
        ):
            results = run_startup_checks(checks)
        return results

    def test_results_by_name(self):
        """Each check's result is returned by its name."""

        def passes() -> bool:
            return True

        def fails() -> bool:
            return False

        self.assertEqual(self.run_checks([passes, fails]), {"passes": True, "fails": False})

    def test_an_error_is_a_failure_logged_by_type(self):
        """A check that raises an error has failed, and only the error's type is logged, not its message."""

        def raises() -> bool:
            raise RuntimeError("arn:aws:eks:ca-central-1:000000000000:cluster/x")

        with self.assertLogs(MODULE, level="WARNING") as captured:
            results = self.run_checks([raises])
        self.assertEqual(results, {"raises": False})
        message = captured.records[0].getMessage()
        self.assertIn("RuntimeError", message)
        self.assertNotIn("arn:aws", message)

    def test_once_per_server(self):
        """Only the first process of a server runs the checks."""
        check = Mock(return_value=True, __name__="check")
        self.assertEqual(self.run_checks([check], first=False), {})
        check.assert_not_called()

    def test_not_in_the_unit_tests(self):
        """The checks do not run in the unit tests, so that nothing reaches the cluster."""
        check = Mock(return_value=True, __name__="check")
        self.assertEqual(run_startup_checks([check]), {})
        check.assert_not_called()

    def test_the_lists(self):
        """Each kind of server has its own checks: only the web server checks the broker."""
        for checks in (WEB_SERVER_CHECKS, WORKER_CHECKS):
            for check in (check_database, check_cache, check_kubernetes):
                self.assertIn(check, checks)
        self.assertIn(check_broker, WEB_SERVER_CHECKS)
        self.assertNotIn(check_broker, WORKER_CHECKS)
        self.assertEqual(TOOL_WORKER_CHECKS, (check_tool_worker_isolation, check_tool_worker_redis))


class TestHelpers(SmarterTestBase):
    """
    Test the functions on which the startup checks rely.

    ``error_description()`` describes an error without its message, which can contain a host or a user name.
    ``can_connect()`` determines whether an address can be reached, and closes the connection. Sockets are patched.
    """

    def test_error_description(self):
        """An error is described by its type and its numeric code, if it has one, and never by its message."""
        self.assertEqual(
            error_description(OperationalError(1045, "Access denied for user 'someone'")), "OperationalError 1045"
        )
        self.assertEqual(error_description(RuntimeError("private")), "RuntimeError")

    def test_can_connect(self):
        """A connection that succeeds returns True and is closed, and one that fails returns False."""
        with patch(f"{MODULE}.socket.create_connection") as create:
            self.assertTrue(can_connect("example.com", 443, timeout=1.0))
        create.assert_called_once_with(("example.com", 443), timeout=1.0)
        create.return_value.__exit__.assert_called_once()
        with patch(f"{MODULE}.socket.create_connection", side_effect=TimeoutError()):
            self.assertFalse(can_connect("example.com", 443))


def with_redis_username(username):
    """
    Patch the Redis username in the settings.

    The settings cannot be changed, so their class is patched.

    :param username: The username, or None for the default user.
    :returns: The patch, as a context manager.
    """
    patch_ = patch.object(
        Settings, "subsystem_redis_username", new_callable=PropertyMock, return_value=username, create=True
    )
    return patch_


def in_the_extension_worker():
    """
    Patch the settings to be those of the Extension worker, which has no database and its own queue.

    The settings cannot be changed, so their class is patched.

    :returns: The patches, as one context manager.
    """
    stack = ExitStack()
    stack.enter_context(
        patch.object(Settings, "database_unavailable", new_callable=PropertyMock, return_value=True, create=True)
    )
    stack.enter_context(
        patch.object(
            Settings,
            "app_tools_worker_queue",
            new_callable=PropertyMock,
            return_value="extensions_celery_task_queue",
            create=True,
        )
    )
    return stack


def refusing_client(allowed_queue: str) -> MagicMock:
    """
    Return a mock Redis client that refuses everything except the length of one queue, as a worker's ACL does.

    :param allowed_queue: The queue whose length can be read.
    :returns: The mock.
    """
    client = MagicMock()

    def llen(key):
        if key == allowed_queue:
            return 0
        raise NoPermissionError("NOPERM")

    client.llen.side_effect = llen
    for method in ("smembers", "hlen", "exists", "scan", "pubsub_channels"):
        getattr(client, method).side_effect = NoPermissionError("NOPERM")
    return client


class TestToolWorkerRedis(SmarterTestBase):
    """
    Test the startup check that verifies that the tool worker has only limited access to Redis.

    Redis also contains the sessions and the queues of the other workers, so the tool worker connects as a user who may
    access only its own keys. The check attempts several forbidden operations, called probes, and logs an error for each
    one that Redis allows. The Redis client is a mock from :func:`refusing_client`.
    """

    def test_breaches(self):
        """A probe is a violation if Redis allows it, or if it cannot be checked, but not if Redis refuses it."""

        def refused():
            raise NoPermissionError("NOPERM")

        def lost():
            raise RedisConnectionError("gone")

        probes = [("refused", refused), ("allowed", lambda: 1), ("lost", lost)]
        with self.assertLogs(MODULE, level="WARNING"):
            breaches = tool_worker_redis_breaches(probes)
        self.assertEqual(breaches, ["allowed", "lost"])

    def test_default_user_is_a_breach(self):
        """Without a username, the tool worker would be Redis's default user, so the check fails."""
        with with_redis_username(None), self.assertLogs(MODULE, level="ERROR") as captured:
            self.assertFalse(check_tool_worker_redis())
        self.assertIn("default user", "\n".join(captured.output))

    def test_every_probe_refused(self):
        """The check passes if the ``tools`` user can read its own queue, and every probe is refused."""
        tools_queue = smarter_settings.app_tools_tasks_celery_task_queue
        client = refusing_client(tools_queue)
        with (
            with_redis_username(RedisAclUsers.TOOL_WORKER),
            patch(f"{MODULE}.redis_client", return_value=client),
            self.assertLogs(MODULE, level="INFO") as captured,
        ):
            self.assertTrue(check_tool_worker_redis())
        output = "\n".join(captured.output)
        self.assertIn("reaches only its own keys", output)
        self.assertNotIn("breach", output)
        # each line is a sentence: "can't" and the probe's action.
        self.assertIn("Redis user tools can't read the sessions.", output)
        self.assertIn("Redis user tools can't list the keys.", output)

    def test_an_allowed_probe_is_logged(self):
        """A probe that Redis allows is logged as an error that names what can be read."""
        tools_queue = smarter_settings.app_tools_tasks_celery_task_queue
        client = refusing_client(tools_queue)
        client.exists.side_effect = None
        client.exists.return_value = 0
        with (
            with_redis_username(RedisAclUsers.TOOL_WORKER),
            patch(f"{MODULE}.redis_client", return_value=client),
            self.assertLogs(MODULE, level="ERROR") as captured,
        ):
            self.assertFalse(check_tool_worker_redis())
        output = "\n".join(captured.output)
        self.assertIn("the sessions", output)
        self.assertIn("RedBeat's schedule", output)

    def test_own_queue_unreadable(self):
        """The check fails if the user cannot read its own queue, because it could run no tool call."""
        client = refusing_client("another queue")
        with (
            with_redis_username(RedisAclUsers.TOOL_WORKER),
            patch(f"{MODULE}.redis_client", return_value=client),
            self.assertLogs(MODULE, level="WARNING") as captured,
        ):
            self.assertFalse(check_tool_worker_redis())
        self.assertIn("can't read its own queue", "\n".join(captured.output))

    def test_redis_client(self):
        """The client has the database of the URL, and the timeout of the startup checks."""
        client = redis_client("redis://:pw@smarter-redis:6379/2")
        kwargs = client.connection_pool.connection_kwargs
        self.assertEqual(kwargs["db"], 2)
        self.assertEqual(kwargs["socket_timeout"], 2)


class TestToolWorkerReadiness(SmarterTestBase):
    """
    Test the last line that the tool worker logs when it starts, which summarizes its startup checks.

    An operator learns from this one line whether the worker is correctly configured, which tasks it runs and from which
    queue. The line claims only what was checked. Each test passes the results of the checks to
    ``log_tool_worker_readiness()``, and patches the environment to be inside or outside a pod.
    """

    TASKS = ["smarter.apps.llmtool.tasks.run_tool_call"]
    QUEUE = "tools_celery_task_queue"

    def test_every_check_passed(self):
        """If every check passed, one line states the worker's tasks, its queue and its isolation."""
        results = {"check_tool_worker_isolation": True, "check_tool_worker_redis": True}
        with (
            patch.dict(os.environ, POD_ENVIRONMENT, clear=True),
            self.assertLogs(MODULE, level="INFO") as captured,
        ):
            self.assertTrue(log_tool_worker_readiness(results, self.TASKS, self.QUEUE))
        self.assertEqual(len(captured.records), 1)
        record = captured.records[0]
        self.assertEqual(record.levelname, "INFO")
        message = record.getMessage()
        self.assertIn("Startup checks passed", message)
        self.assertIn("the tool worker is correctly configured to run tool calls.", message)
        self.assertIn("runs only smarter.apps.llmtool.tasks.run_tool_call, from tools_celery_task_queue", message)
        self.assertIn("It is isolated (ADR-038)", message)

    def test_the_extension_worker(self):
        """The line of the Extension worker names that worker and describes its own task (#1077)."""
        results = {"check_tool_worker_isolation": True, "check_tool_worker_redis": True}
        with (
            in_the_extension_worker(),
            patch.dict(os.environ, POD_ENVIRONMENT, clear=True),
            self.assertLogs(MODULE, level="INFO") as captured,
        ):
            log_tool_worker_readiness(results, self.TASKS, "extensions_celery_task_queue")
        message = captured.records[0].getMessage()
        self.assertIn(
            "the Extension worker is correctly configured to run Extensions' code, each call in a process of its own.",
            message,
        )
        self.assertIn("from extensions_celery_task_queue", message)

    def test_outside_kubernetes_isolation_is_not_claimed(self):
        """Outside Kubernetes, the line states that the isolation was not checked."""
        results = {"check_tool_worker_isolation": True, "check_tool_worker_redis": True}
        with patch.dict(os.environ, {}, clear=True), self.assertLogs(MODULE, level="INFO") as captured:
            log_tool_worker_readiness(results, self.TASKS, self.QUEUE)
        message = captured.records[0].getMessage()
        self.assertNotIn("It is isolated", message)
        self.assertIn("Its isolation (ADR-038) is checked only in Kubernetes", message)

    def test_a_check_failed(self):
        """If a check failed, the line is an error that names it."""
        results = {"check_tool_worker_isolation": True, "check_tool_worker_redis": False}
        with self.assertLogs(MODULE, level="INFO") as captured:
            self.assertFalse(log_tool_worker_readiness(results, self.TASKS, self.QUEUE))
        self.assertEqual(len(captured.records), 1)
        record = captured.records[0]
        self.assertEqual(record.levelname, "ERROR")
        self.assertIn("NOT correctly configured", record.getMessage())
        self.assertIn("check_tool_worker_redis", record.getMessage())

    def test_nothing_when_the_checks_did_not_run(self):
        """If no checks ran, nothing is logged."""
        with patch(f"{MODULE}.logger") as logger:
            self.assertFalse(log_tool_worker_readiness({}, self.TASKS, self.QUEUE))
        logger.info.assert_not_called()
        logger.error.assert_not_called()


def assert_cache_results_caches(test: SmarterTestBase, username: str, password: str, suffix: str) -> None:
    """
    Check that a restricted worker can cache the results of a function with ``@cache_results``.

    The function configures the cache as the Helm chart and docker-compose do for the worker: in the cache's database,
    as the worker's Redis user, and with the key prefix ``<user>_cache``. It then calls a cached function twice, and the
    second call must return the cached result. It uses the test stack's Redis, so the user's real ACL applies. If the
    ACL refused the access, the function would run without the cache, and log a warning.

    :param test: The test case.
    :param username: The worker's Redis user, e.g. ``tools``.
    :param password: The user's password in the test stack.
    :param suffix: The argument of the cached function, which is unique to the test, so that no other test shares its
        key.
    """
    server = redis_server_url("smarter-redis:6379", username, password)
    own_cache = {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": f"{server}/1",
        "KEY_PREFIX": f"{username}_cache",
        "OPTIONS": {"SOCKET_CONNECT_TIMEOUT": 2, "SOCKET_TIMEOUT": 5},
    }
    calls = []

    @cache_results(timeout=60)
    def cached_double(value: str) -> str:
        calls.append(value)
        return value * 2

    with patch.dict(os.environ, {"CACHE_RESULTS_CACHE": json.dumps(own_cache)}):
        with test.assertNoLogs("cache_results", "WARNING"):
            first = cached_double(suffix)
            second = cached_double(suffix)
        cached_double.invalidate(suffix)
    test.assertEqual(first, suffix * 2)
    test.assertEqual(second, suffix * 2)
    test.assertEqual(calls, [suffix], "the second call must be a cache hit")


def assert_call_keys_claimed_once(test, worker_cache: Redis, own_queue: str, other_queue: str, suffix: str) -> None:
    """
    Check that a restricted worker can read the key of each of its calls only once (#1304).

    The app encrypts a call for the worker, and stores the call's key in the cache's database. The worker's Redis user
    may only remove and return a key of its own queue, with GETDEL. It may not read a key without removing it, write
    one, list the keys, or remove a key of another queue.

    :param test: The test case.
    :param worker_cache: A connection to the cache's database as the worker's user.
    :param own_queue: The worker's queue.
    :param other_queue: The queue of the other restricted worker.
    :param suffix: A text that is unique to the test, so that no other test shares its keys.
    """
    admin_cache = Redis.from_url(str(settings.CACHES["default"]["LOCATION"]))
    test.addCleanup(admin_cache.close)
    own_key = call_key_name(own_queue, f"test-{suffix}")
    other_key = call_key_name(other_queue, f"test-{suffix}")
    for key in (own_key, other_key):
        test.addCleanup(admin_cache.delete, key)
        admin_cache.set(key, "wrapped-key", ex=60)
    with test.assertRaises(NoPermissionError):
        worker_cache.get(own_key)
    with test.assertRaises(NoPermissionError):
        worker_cache.set(own_key, "forged", ex=60)
    with test.assertRaises(NoPermissionError):
        worker_cache.scan(0, match=f"{CALL_KEY_PREFIX}:*")
    with test.assertRaises(NoPermissionError):
        worker_cache.keys(f"{CALL_KEY_PREFIX}:*")
    with test.assertRaises(NoPermissionError):
        worker_cache.getdel(other_key)
    test.assertEqual(worker_cache.getdel(own_key), b"wrapped-key")
    test.assertIsNone(worker_cache.getdel(own_key))
    test.assertEqual(admin_cache.get(other_key), b"wrapped-key")


class TestPlatformCacheResults(SmarterTestBase):
    """
    Test that the platform's ordinary processes cache results in the default cache.

    Only the tool worker and the Extension worker have a Redis user and a separate cache for ``@cache_results``. The
    test process is configured like the web server, so the test examines its own settings.
    """

    def test_no_cache_of_its_own(self):
        """The test process, like the web server, has no Redis user and no separate cache."""
        self.assertFalse(smarter_settings.subsystem_redis_username)
        self.assertFalse(os.environ.get("CACHE_RESULTS_CACHE"))
        self.assertNotIn("CACHE", settings.CACHE_RESULTS)
        self.assertEqual(settings.CACHE_RESULTS["CACHE_ALIAS"], "default")


class TestToolWorkerRedisAcl(SmarterTestBase):
    """
    Test the real access rules of the tool worker's Redis user, ``tools``, against the test stack's Redis.

    If the rules are too strict, tool calls fail. If they are too permissive, the code in the tool worker could reach
    the sessions or the queue of another worker. The user's rules in ``docker-compose.yml`` and
    ``docker-compose.shard.yml`` are those of the Helm chart's ``redis.master.preExecCmds``, and a test of the chart
    keeps the three identical.

    ``setUpClass()`` connects to the databases of the broker, the cache and the sessions, both as ``tools`` and as
    Redis's default user, ``admin``. The tests write only keys of their own, which contain ``suffix``, and delete them.
    """

    tools: Redis
    tools_cache: Redis
    tools_sessions: Redis
    admin: Redis
    admin_cache: Redis
    admin_sessions: Redis
    suffix: str

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        server = redis_server_url(
            "smarter-redis:6379", RedisAclUsers.TOOL_WORKER, RedisAclUsers.LOCAL_TOOL_WORKER_PASSWORD
        )
        cls.tools = Redis.from_url(f"{server}/0")
        cls.tools_cache = Redis.from_url(f"{server}/1")
        cls.tools_sessions = Redis.from_url(f"{server}/2")
        cls.admin = Redis.from_url(settings.CELERY_BROKER_URL)
        cls.admin_cache = Redis.from_url(str(settings.CACHES["default"]["LOCATION"]))
        cls.admin_sessions = Redis.from_url(str(settings.CACHES["sessions"]["LOCATION"]))
        cls.suffix = uuid.uuid4().hex

    @classmethod
    def tearDownClass(cls):
        for client in (cls.tools, cls.tools_cache, cls.tools_sessions, cls.admin, cls.admin_cache, cls.admin_sessions):
            client.close()
        super().tearDownClass()

    def test_every_probe_refused_to_the_tools_user(self):
        """Redis refuses all probes of the startup check to the ``tools`` user."""
        probes = tool_worker_redis_probes(self.tools, self.tools_cache, self.tools_sessions)
        self.assertEqual(tool_worker_redis_breaches(probes), [])

    def test_every_probe_allowed_to_the_default_user(self):
        """Redis allows all probes to the default user, so the check would detect a missing ACL."""
        probes = tool_worker_redis_probes(self.admin, self.admin_cache, self.admin_sessions)
        breaches = tool_worker_redis_breaches(probes)
        self.assertEqual(len(breaches), len(probes))

    def test_its_queue_and_kombus_keys_under_it(self):
        """The ``tools`` user can use its own queue, and the keys under it in which kombu tracks its messages."""
        key = f"{smarter_settings.app_tools_tasks_celery_task_queue}.test-{self.suffix}"
        self.addCleanup(self.admin.delete, key)
        self.tools.rpush(key, "message")
        self.assertEqual(self.tools.lpop(key), b"message")
        unacked = f"{smarter_settings.app_tools_tasks_celery_task_queue}.unacked"
        self.tools.hlen(unacked)

    def test_cannot_push_to_another_queue(self):
        """The ``tools`` user cannot add a task to the infrastructure queue, whose worker has more permissions."""
        queue = smarter_settings.app_infrastructure_tasks_celery_task_queue
        with self.assertRaises(NoPermissionError):
            self.tools.rpush(queue, "forged")

    def test_cannot_rebind_its_queue(self):
        """The ``tools`` user cannot change the set with which kombu routes messages to its queue."""
        binding = f"_kombu.binding.{smarter_settings.app_tools_tasks_celery_task_queue}"
        with self.assertRaises(NoPermissionError):
            self.tools.sadd(binding, "forged")

    def test_results(self):
        """The ``tools`` user can write, read and publish the results of tool calls."""
        key = f"celery-task-meta-test-{self.suffix}"
        self.addCleanup(self.admin.delete, key)
        self.tools.set(key, "result", ex=60)
        self.assertEqual(self.tools.get(key), b"result")
        self.tools.publish(key, "result")

    def test_extension_archives_are_read_only(self):
        """The ``tools`` user can read an Extension's archive from the cache, but not replace it."""
        key = f"{settings.CACHE_KEY_PREFIX}:1:smarter:extension:archive:test-{self.suffix}"
        self.addCleanup(self.admin_cache.delete, key)
        self.admin_cache.set(key, "archive", ex=60)
        self.assertEqual(self.tools_cache.get(key), b"archive")
        with self.assertRaises(NoPermissionError):
            self.tools_cache.set(key, "replaced")

    def test_cache_results(self):
        """The ``tools`` user can cache results with ``@cache_results``, under its own keys."""
        assert_cache_results_caches(
            self, RedisAclUsers.TOOL_WORKER, RedisAclUsers.LOCAL_TOOL_WORKER_PASSWORD, self.suffix
        )

    def test_no_other_cache(self):
        """The ``tools`` user cannot write to the platform's cache or to the Extension worker's."""
        for key in (
            f"{settings.CACHE_KEY_PREFIX}:1:test-{self.suffix}",
            f"{RedisAclUsers.EXTENSION_WORKER}_cache:1:test-{self.suffix}",
        ):
            with self.subTest(key=key):
                with self.assertRaises(NoPermissionError):
                    self.tools_cache.set(key, "forged", ex=60)

    def test_call_keys_are_claimed_once(self):
        """The ``tools`` user can claim each call key of its own queue once, and no other key."""
        assert_call_keys_claimed_once(
            self,
            self.tools_cache,
            smarter_settings.app_tools_tasks_celery_task_queue,
            smarter_settings.app_extensions_tasks_celery_task_queue,
            self.suffix,
        )

    def test_log_streams_are_write_only(self):
        """The ``tools`` user can add records to the console's log streams, but not read them."""
        key = f"stream:logs:test-{self.suffix}"
        self.addCleanup(self.admin_cache.delete, key)
        self.tools_cache.xadd(key, {"data": "record"})
        self.tools_cache.publish(f"logs:test-{self.suffix}", "record")
        with self.assertRaises(NoPermissionError):
            self.tools_cache.xrange(key)

    def test_cannot_list_or_subscribe(self):
        """The ``tools`` user cannot list keys or channels, or subscribe to a user's log."""
        with self.assertRaises(NoPermissionError):
            self.tools.keys("*")
        with self.assertRaises(NoPermissionError):
            self.tools.scan(0)
        with self.assertRaises(NoPermissionError):
            self.tools.pubsub_channels()
        pubsub = self.tools.pubsub()
        self.addCleanup(pubsub.close)
        with self.assertRaises(NoPermissionError):
            pubsub.subscribe("logs:global")
            pubsub.get_message(timeout=1)

    def test_cannot_read_a_session(self):
        """The ``tools`` user cannot read a session."""
        key = f":1:django.contrib.sessions.cachetest{self.suffix}"
        self.addCleanup(self.admin_sessions.delete, key)
        self.admin_sessions.set(key, "session", ex=60)
        with self.assertRaises(NoPermissionError):
            self.tools_sessions.get(key)


class TestExtensionWorkerRedisAcl(SmarterTestBase):
    """
    Test the real access rules of the Extension worker's Redis user, ``extensions``, against the test stack's Redis.

    The Extension worker runs the code of Extensions, so its user may access its own queue, but not the queue of the
    tool worker, in which calls wait with their credentials (#1077). The rules are those of the Helm chart.
    ``setUpClass()`` connects to the databases of the broker, the cache and the sessions as ``extensions``, and to the
    broker's as Redis's default user, ``admin``. The tests write only keys of their own, which contain ``suffix``, and
    delete them.
    """

    extensions: Redis
    extensions_cache: Redis
    extensions_sessions: Redis
    admin: Redis
    suffix: str

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        server = redis_server_url(
            "smarter-redis:6379", RedisAclUsers.EXTENSION_WORKER, RedisAclUsers.LOCAL_EXTENSION_WORKER_PASSWORD
        )
        cls.extensions = Redis.from_url(f"{server}/0")
        cls.extensions_cache = Redis.from_url(f"{server}/1")
        cls.extensions_sessions = Redis.from_url(f"{server}/2")
        cls.admin = Redis.from_url(settings.CELERY_BROKER_URL)
        cls.suffix = uuid.uuid4().hex

    @classmethod
    def tearDownClass(cls):
        for client in (cls.extensions, cls.extensions_cache, cls.extensions_sessions, cls.admin):
            client.close()
        super().tearDownClass()

    def test_every_probe_refused(self):
        """Redis refuses all probes of the startup check to the ``extensions`` user."""
        with in_the_extension_worker():
            probes = tool_worker_redis_probes(self.extensions, self.extensions_cache, self.extensions_sessions)
        descriptions = [description for description, _probe in probes]
        self.assertIn("read the tool worker's queue", descriptions)
        self.assertEqual(tool_worker_redis_breaches(probes), [])

    def test_its_own_queue(self):
        """The ``extensions`` user can add messages to its own queue, and remove them."""
        key = f"{smarter_settings.app_extensions_tasks_celery_task_queue}.test-{self.suffix}"
        self.addCleanup(self.admin.delete, key)
        self.extensions.rpush(key, "message")
        self.assertEqual(self.extensions.lpop(key), b"message")

    def test_cannot_read_the_tools_queue(self):
        """The ``extensions`` user cannot read the tool worker's queue, whose calls contain credentials."""
        with self.assertRaises(NoPermissionError):
            self.extensions.llen(smarter_settings.app_tools_tasks_celery_task_queue)
        with self.assertRaises(NoPermissionError):
            self.extensions.hlen(f"{smarter_settings.app_tools_tasks_celery_task_queue}.unacked")

    def test_call_keys_are_claimed_once(self):
        """The ``extensions`` user can claim each call key of its own queue once, and no other key."""
        assert_call_keys_claimed_once(
            self,
            self.extensions_cache,
            smarter_settings.app_extensions_tasks_celery_task_queue,
            smarter_settings.app_tools_tasks_celery_task_queue,
            self.suffix,
        )

    def test_cache_results(self):
        """The ``extensions`` user can cache results with ``@cache_results``, under its own keys."""
        assert_cache_results_caches(
            self, RedisAclUsers.EXTENSION_WORKER, RedisAclUsers.LOCAL_EXTENSION_WORKER_PASSWORD, self.suffix
        )

    def test_no_other_cache(self):
        """The ``extensions`` user cannot write to the platform's cache or to the tool worker's."""
        for key in (
            f"{settings.CACHE_KEY_PREFIX}:1:test-{self.suffix}",
            f"{RedisAclUsers.TOOL_WORKER}_cache:1:test-{self.suffix}",
        ):
            with self.subTest(key=key):
                with self.assertRaises(NoPermissionError):
                    self.extensions_cache.set(key, "forged", ex=60)

    def test_results_and_archives(self):
        """The ``extensions`` user can write and read its calls' results, and may read the archives of Extensions."""
        key = f"celery-task-meta-test-{self.suffix}"
        self.addCleanup(self.admin.delete, key)
        self.extensions.set(key, "result", ex=60)
        self.assertEqual(self.extensions.get(key), b"result")
        archive = f"{settings.CACHE_KEY_PREFIX}:1:smarter:extension:archive:test-{self.suffix}"
        self.assertIsNone(self.extensions_cache.get(archive))


class TestRunWorkerStartupChecks(SmarterTestBase):
    """
    Test which startup checks a Celery worker runs, which depends on its kind.

    An ordinary worker checks its database, cache and Kubernetes cluster. The tool worker has no database, so it checks
    its isolation and its Redis user instead, and then logs a summary. The checks themselves are patched, so that only
    their selection is tested.
    """

    def test_worker(self):
        """A worker with a database runs the ordinary checks, and logs no summary."""
        with (
            patch("smarter.apps.core.infrastructure.startup.run_startup_checks", return_value={}) as run,
            patch("smarter.apps.core.infrastructure.startup.log_tool_worker_readiness") as readiness,
        ):
            run_worker_startup_checks(["a.task"])
        run.assert_called_once_with(WORKER_CHECKS)
        readiness.assert_not_called()

    def test_tool_worker(self):
        """The tool worker runs its own checks, and then logs a summary with its tasks."""
        results = {"check_tool_worker_isolation": True, "check_tool_worker_redis": True}
        with (
            patch.object(Settings, "database_unavailable", new_callable=PropertyMock, return_value=True, create=True),
            patch("smarter.apps.core.infrastructure.startup.run_startup_checks", return_value=results) as run,
            patch("smarter.apps.core.infrastructure.startup.log_tool_worker_readiness") as readiness,
        ):
            returned = run_worker_startup_checks(["a.task"])
        run.assert_called_once_with(TOOL_WORKER_CHECKS)
        readiness.assert_called_once_with(results, ["a.task"], smarter_settings.tool_worker_queue)
        self.assertEqual(returned, results)

    def test_connected_to_worker_starting(self):
        """The checks run when a worker sends the ``worker_starting`` signal."""
        with patch("smarter.apps.core.infrastructure.startup.run_worker_startup_checks") as checks:
            worker_starting.send(sender=None, tasks=["a.task"])
        checks.assert_called_once_with(["a.task"])
