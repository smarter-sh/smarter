"""
The startup checks: how a Smarter server verifies its dependencies before the first request needs them.

A server that cannot reach its database still starts, and fails later, at the first request, the first deployment or the
next run of a periodic task. The checks in this module move the discovery to the start of the server, where the first
lines of the pod's log report each dependency. The settings check the AWS credentials in the same way
(:func:`~smarter.common.conf.settings.aws.aws_credentials_work`).

**What it provides**

- **The checks of a dependency**: :func:`check_database`, :func:`check_cache`, :func:`check_broker` and
  :func:`check_kubernetes`.
- **The checks of the tool worker's isolation**: the tool worker runs code that manifest and extension authors supply,
  so it must have no credentials of the platform. :func:`check_tool_worker_isolation` verifies its environment and its
  network (ADR-038), and :func:`check_tool_worker_redis` verifies its access to Redis (ADR-030).
- **The lists**: :data:`WEB_SERVER_CHECKS`, :data:`WORKER_CHECKS` and :data:`TOOL_WORKER_CHECKS` define which checks run
  in which server.
- **The runner**: :func:`run_startup_checks` runs a list of checks.

**How it works**

1. A process starts. In the web server, :mod:`smarter.asgi` calls :func:`run_startup_checks` with the web server's list.
   In a Celery worker, the ``worker_starting`` signal (:data:`smarter.lib.celery_conf.worker_starting`) calls
   :func:`run_worker_startup_checks`, which selects the list for the kind of worker.
2. :func:`run_startup_checks` runs the checks in the first of the server's worker processes only, so that the results
   are logged once.
3. Each check logs its own result: information if it passes, or a warning that names what to verify if it fails. For
   example: ``The database smarter@smarter-mariadb:3306 is not reachable: OperationalError 2003. Check its host, port
   and credentials.`` A tool worker that can reach something forbidden is logged as an error.
4. In the tool worker, :func:`log_tool_worker_readiness` summarizes the results in a final line.

**Rules**

- **A check never prevents a server from starting.** A failed check is only logged, and :func:`run_startup_checks`
  catches every exception.
- **The log contains no secrets.** :func:`error_description` omits the message of an exception, which can contain a host
  or a user name, and URLs are logged without their passwords.
- **The checks run only in servers.** Celery Beat, ``manage.py`` commands, the Docker build and the unit tests do not
  run them. An ``AppConfig.ready()`` would run them in all of these, which is why the checks are not started there.
"""

import os
import socket
from collections.abc import Callable, Sequence
from typing import Optional

from cache_results import lazy_cache
from django.conf import settings
from django.db import connection
from redis import Redis
from redis.exceptions import NoPermissionError, RedisError

from smarter.apps.backoffice.llmtool.runner.encryption import call_key_name
from smarter.common.conf import smarter_settings
from smarter.common.helpers.processes import is_first_worker
from smarter.common.helpers.startup_banner import mask_url
from smarter.lib import logging
from smarter.lib.unittest import running_unit_tests

from .services import infrastructure
from .services.kubernetes import (
    KubectlKubernetesService,
    in_cluster_server,
)

logger = logging.getSmarterLogger(__name__)

StartupCheck = Callable[[], bool]
"""The type of a startup check: a function without arguments that logs its own result, and returns whether it passed."""

STARTUP_CHECK_TIMEOUT = 2
"""
The time that a check waits for a connection, or for the Celery broker, in seconds.

The database is an exception, because its connection has a timeout of its own.
"""

CACHE_CHECK_KEY = "smarter.apps.core.infrastructure.startup.check_cache"
"""The key that :func:`check_cache` writes and reads back."""

INSTANCE_METADATA_SERVICE = ("169.254.169.254", 80)
"""
The address of the cloud's instance metadata service, from which a program can obtain the IAM role of its node.

The tool worker must not be able to reach it.
"""

INTERNET_HOST = ("example.com", 443)
"""A public host, reserved for examples (RFC 2606), that the tool worker must reach: tool calls need the internet."""

TOOL_WORKER_FORBIDDEN_VARIABLES = (
    "AWS_ACCESS_KEY_ID",
    "AWS_ROLE_ARN",
    "AWS_CONTAINER_CREDENTIALS_FULL_URI",
    "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI",
)
"""Environment variables that give boto3 credentials, which the tool worker must never have."""

TOOL_WORKER_FORBIDDEN_NAME_PARTS = ("PASSWORD", "SECRET", "API_KEY", "TOKEN", "FERNET")
"""
Parts of an environment variable's name that mark it as a credential.

For example ``SMARTER_SUBSYSTEM_SQL_PASSWORD``, ``DJANGO_SECRET_KEY``, ``AWS_WEB_IDENTITY_TOKEN_FILE`` or
``SMARTER_APP_PROVIDER_OPENAI_API_KEY``. The tool worker's environment is an allowlist (``smarter.toolsEnv`` in the Helm chart), so a name like these in it is
a credential that was added by mistake. The broker's and the cache's urls carry Redis's password, which
the tool worker needs, under names that don't match.
"""

TOOL_WORKER_ALLOWED_CREDENTIALS = ("SMARTER_SUBSYSTEM_REDIS_PASSWORD",)
"""
The one credential that the tool worker holds: the password of its own Redis ACL user, ``tools``.

With it, the tool worker takes its tasks from the broker and reads Extensions' archives from the cache.
The user's ACL limits it to those keys (ADR-030, rule 8), which :func:`check_tool_worker_redis` confirms.
"""

SESSION_KEY_PROBE = ":1:django.contrib.sessions.cache" + "0" * 32
"""
A session's key in Redis's database 2, which the tool worker must not read.

Django's cache session backend keys each session by its cookie's value, so a session's key name is a
sign-in. No session has this one: the probe only asks whether the tool worker may look.
"""

CALL_KEY_PROBE = "startup-probe"
"""The id of a tool call whose key the startup check tries to read, which no call has."""


# ------------------------------------------------------------------------------
# helpers
# ------------------------------------------------------------------------------
def error_description(error: Exception) -> str:
    """
    Describe an exception by its type, and its numeric code if it has one, without its message.

    The message can contain a cluster's ARN, a host name or a user name. The code is sufficient to distinguish, for
    example, "access denied" (MySQL's 1045) from "can't connect" (2003).

    :param error: The exception.
    :returns: The description, e.g. ``OperationalError 2003`` or ``RuntimeError``.
    """
    name = type(error).__name__
    if error.args and isinstance(error.args[0], int):
        description = f"{name} {error.args[0]}"
        return description
    return name


def credential_variables() -> list[str]:
    """
    Return the names of the environment variables that contain credentials forbidden in the tool worker.

    A variable is included if it is not empty, and either is in :data:`TOOL_WORKER_FORBIDDEN_VARIABLES` or has a name
    that contains one of :data:`TOOL_WORKER_FORBIDDEN_NAME_PARTS`. Those in :data:`TOOL_WORKER_ALLOWED_CREDENTIALS` are
    excluded.

    :returns: The names, sorted. The values are never returned.
    """
    names = []
    for name, value in os.environ.items():
        if not value:
            continue
        if name in TOOL_WORKER_ALLOWED_CREDENTIALS:
            continue
        if name in TOOL_WORKER_FORBIDDEN_VARIABLES:
            names.append(name)
            continue
        for part in TOOL_WORKER_FORBIDDEN_NAME_PARTS:
            if part in name:
                names.append(name)
                break
    names.sort()
    return names


def can_connect(host: str, port: int, timeout: float = STARTUP_CHECK_TIMEOUT) -> bool:
    """
    Return whether a TCP connection to a host's port succeeds.

    :param host: The host's name or address.
    :param port: The port.
    :param timeout: The timeout, in seconds. A network policy that drops the packets delays the result by the whole
        timeout.
    :returns: True if the connection was established, which is then closed.
    """
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


# ------------------------------------------------------------------------------
# Kubernetes
# ------------------------------------------------------------------------------
def kubernetes_credentials() -> str:
    """
    Describe the credentials with which kubectl authenticates, for a log message.

    :returns: ``the pod's ServiceAccount`` in a pod that has a ServiceAccount token (see
        :func:`~smarter.apps.core.infrastructure.services.kubernetes.in_cluster_server`), otherwise ``the kubeconfig``.
    """
    if in_cluster_server():
        return "the pod's ServiceAccount"
    return "the kubeconfig"


def kubernetes_problem(configured: bool, credentials: str, namespace: str, reason: Optional[str] = None) -> str:
    """
    Explain why the Kubernetes service is not ready, and what an operator should verify.

    :param configured: Whether kubectl is configured for the cluster
        (:attr:`~smarter.apps.core.infrastructure.services.kubernetes.KubectlKubernetesService.configured`).
    :param credentials: The description of kubectl's credentials, from :func:`kubernetes_credentials`.
    :param namespace: The environment's namespace.
    :param reason: The reason that kubectl could not read the namespace
        (:attr:`~smarter.apps.core.infrastructure.services.kubernetes.KubectlKubernetesService.namespace_unverified_reason`),
        or None if it is unknown. The explanation then names every possible cause.
    :returns: The explanation.
    """
    if not configured:
        problem = (
            "kubectl is not configured for the cluster: the cloud provider could not write the kubeconfig. "
            "Check the cloud credentials, and the cluster's name and region."
        )
        return problem
    if reason:
        problem = (
            f"{reason}. kubectl authenticates with {credentials}. "
            "Check the namespace, the credentials, and the Role and ClusterRole of the Helm chart."
        )
        return problem
    problem = (
        f"the namespace {namespace} does not exist, or {credentials} is not allowed to read it. "
        "Check the namespace, and the Role and ClusterRole of the Helm chart."
    )
    return problem


def check_kubernetes() -> bool:
    """
    Check that kubectl can reach the cluster, and that the environment's namespace exists.

    The result is logged: as information if the check passes, or as a warning with the explanation of
    :func:`kubernetes_problem`.

    :returns: True if the cluster is ready.
    """
    namespace = smarter_settings.environment_namespace
    credentials = kubernetes_credentials()
    kubernetes = infrastructure.kubernetes
    configured = True
    if isinstance(kubernetes, KubectlKubernetesService):
        # kubectl that isn't configured tries to write the kubeconfig again, and warns again,
        # each time configured is read, so it is read once, here.
        configured = kubernetes.configured
    ready = False
    if configured:
        ready = kubernetes.ready
    if ready:
        logger.info(
            "Kubernetes is configured: kubectl authenticates with %s, and the namespace %s exists.",
            credentials,
            namespace,
        )
        return True
    if isinstance(kubernetes, KubectlKubernetesService):
        # the namespace was read only when kubectl is configured.
        reason = kubernetes.namespace_unverified_reason
        problem = kubernetes_problem(configured, credentials, namespace, reason)
    else:
        problem = f"the {kubernetes.provider_name} Kubernetes service is not ready."
    logger.warning("Kubernetes is not configured properly. Some features may not work as expected: %s", problem)
    return False


# ------------------------------------------------------------------------------
# the database, Redis and the broker
# ------------------------------------------------------------------------------
def database_description() -> str:
    """
    Describe the platform's database for a log message, without the user name or password.

    :returns: The database's name, host and port, e.g. ``smarter@smarter-mariadb:3306``.
    """
    database = settings.DATABASES["default"]
    description = f"{database.get('NAME')}@{database.get('HOST')}:{database.get('PORT')}"
    return description


def check_database() -> bool:
    """
    Check that the platform's database answers a query.

    The connection is closed afterwards. Otherwise, the pool processes that a Celery worker forks after the check would
    share it.

    :returns: True if the database answered.
    """
    description = database_description()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception as e:  # pylint: disable=broad-exception-caught
        logger.warning(
            "The database %s is not reachable: %s. Check its host, port and credentials.",
            description,
            error_description(e),
        )
        return False
    finally:
        connection.close()
    logger.info("The database %s is reachable.", description)
    return True


def check_cache() -> bool:
    """
    Check that the Redis cache stores a value and returns it.

    The value is stored under :data:`CACHE_CHECK_KEY`, and expires after ten seconds.

    :returns: True if the cache returned the value.
    """
    location = mask_url(str(settings.CACHES["default"].get("LOCATION")))
    try:
        lazy_cache.set(CACHE_CHECK_KEY, True, timeout=10)
        stored = lazy_cache.get(CACHE_CHECK_KEY)
    except Exception as e:  # pylint: disable=broad-exception-caught
        logger.warning("The cache %s is not reachable: %s.", location, error_description(e))
        return False
    if stored is not True:
        logger.warning("The cache %s did not return the value that was stored.", location)
        return False
    logger.info("The cache %s is reachable.", location)
    return True


def check_broker() -> bool:
    """
    Check that the Celery broker accepts a connection, without which the web server cannot queue tasks.

    Celery workers do not need this check, because Celery itself connects to the broker when a worker starts, and logs
    the result.

    :returns: True if the connection was established.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.lib.celery_conf import APP

    url = mask_url(APP.conf.broker_url)
    try:
        with APP.connection_for_write() as broker:
            broker.ensure_connection(max_retries=1, timeout=STARTUP_CHECK_TIMEOUT)
    except Exception as e:  # pylint: disable=broad-exception-caught
        logger.warning("The Celery broker %s is not reachable: %s. Tasks can't be sent.", url, error_description(e))
        return False
    logger.info("The Celery broker %s is reachable.", url)
    return True


# ------------------------------------------------------------------------------
# the tool worker's isolation (ADR-038)
# ------------------------------------------------------------------------------
def tool_worker_forbidden_targets() -> list[tuple[str, str, int]]:
    """
    Return the network addresses that the tool worker must not be able to reach.

    They are the cloud's instance metadata service and, in a pod, the Kubernetes API server. Both are in the private
    ranges that smarter-infrastructure's ``smarter-tools-egress`` network policy denies. MariaDB is not included,
    because SQL plugins may use its port.

    :returns: The description, host and port of each target.
    """
    metadata_host, metadata_port = INSTANCE_METADATA_SERVICE
    targets = [("the instance metadata service", metadata_host, metadata_port)]
    kubernetes_host = os.environ.get("KUBERNETES_SERVICE_HOST")
    if kubernetes_host:
        kubernetes_port = int(os.environ.get("KUBERNETES_SERVICE_PORT", "443"))
        targets.append(("the Kubernetes api", kubernetes_host, kubernetes_port))
    return targets


def check_tool_worker_isolation() -> bool:
    """
    Verify that the tool worker has no platform credentials, and cannot reach the cluster's private addresses (ADR-038).

    The code and the requests of a tool call are chosen by manifest authors, extension authors and the LLM. ADR-038
    therefore requires that tool calls run where there is nothing to steal. A network policy that is weakened, or a
    credential that is added to the tool worker's Secret, does not break any tool call, so nothing else would reveal it.
    The check tests each capability that must be absent, and logs a line for each: information if it is absent, or an
    error if it is present. A last line summarizes them.

    The check also verifies that the tool worker can reach the internet, which tool calls need. A failure is logged as a
    warning, and does not affect the result.

    Outside Kubernetes, the check is skipped. In docker-compose the tool worker shares ``.env``, and the credentials in
    it, with the other services, and there are no network policies.

    :returns: True if every forbidden capability is absent, or the check was skipped.
    """
    if not os.environ.get("KUBERNETES_SERVICE_HOST"):
        logger.info(
            "The tool worker's isolation (ADR-038) is not checked outside Kubernetes: in docker-compose it shares "
            ".env with the other services, and no network policy applies."
        )
        return True
    isolated = True

    present = credential_variables()
    if present:
        logger.error(
            "ADR-038 breach: the tool worker has credentials in its environment: %s. "
            "Check the Helm chart's secret-env-tools.yaml.",
            ", ".join(present),
        )
        isolated = False
    else:
        logger.info(
            "ADR-038 confirmed: the tool worker's environment has no credentials (AWS, database, keys, tokens)."
        )

    if in_cluster_server():
        logger.error(
            "ADR-038 breach: the tool worker has a Kubernetes ServiceAccount token. "
            "Check automountServiceAccountToken in the Helm chart's deployment-worker-tools.yaml."
        )
        isolated = False
    else:
        logger.info("ADR-038 confirmed: the tool worker has no Kubernetes ServiceAccount token.")

    for description, host, port in tool_worker_forbidden_targets():
        if can_connect(host, port):
            logger.error(
                "ADR-038 breach: the tool worker can reach %s (%s:%s). Check that smarter-infrastructure's "
                "smarter-tools-egress network policy exists (enable_enhanced_security), and denies it.",
                description,
                host,
                port,
            )
            isolated = False
        else:
            logger.info("ADR-038 confirmed: the tool worker can't reach %s (%s:%s).", description, host, port)

    internet_host, internet_port = INTERNET_HOST
    if can_connect(internet_host, internet_port):
        logger.info(
            "The tool worker reaches the internet (%s:%s), which tool calls need.", internet_host, internet_port
        )
    else:
        logger.warning(
            "The tool worker can't reach the internet (%s:%s): tool calls that need it will fail.",
            internet_host,
            internet_port,
        )

    if isolated:
        logger.info("The tool worker is isolated: every capability that ADR-038 removes is confirmed absent.")
    else:
        logger.error("The tool worker is NOT isolated: see the ADR-038 breaches above.")
    return isolated


RedisProbe = Callable[[], object]
"""The type of a function that attempts to read something from Redis that must be refused to the tool worker."""


def tool_worker_name() -> str:
    """
    Return the name by which the logs refer to this worker, which has no database access.

    :returns: ``Extension worker`` if the worker runs the code of Extensions, otherwise ``tool worker``.
    """
    if smarter_settings.is_extension_worker:
        return "Extension worker"
    return "tool worker"


def tool_worker_redis_probes(broker: Redis, cache: Redis, sessions: Redis) -> list[tuple[str, RedisProbe]]:
    """
    Return the read operations that Redis must refuse to the tool worker's ACL user.

    Each probe represents something that code in the tool worker could do if the access control list (ACL) were missing:

    - queue a task for another worker, change the routing of its own queue, or insert a message among the other workers'
      unacknowledged messages;
    - edit RedBeat's schedule;
    - read the cache or the users' sessions;
    - read the key of a tool call without claiming it, which would leave the call to run unnoticed, or read the call
      keys of the other worker (issue #1304);
    - list the keys or the channels, whose names include the keys of sessions.

    The probes only read, so they change nothing if the ACL is missing. Reading is sufficient: no pattern of the ACL
    names a key that the user cannot read, so the user cannot write it either.

    :param broker: A client of the broker's database, 0.
    :param cache: A client of the cache's database, 1.
    :param sessions: A client of the sessions' database, 2.
    :returns: The description and the function of each probe. The description completes the phrase "the user can't ...",
        e.g. ``read the sessions``.
    """
    operational_queue = smarter_settings.app_llmclient_tasks_celery_task_queue
    infrastructure_queue = smarter_settings.app_infrastructure_tasks_celery_task_queue
    own_queue = smarter_settings.tool_worker_queue
    # the other worker without a database: the tool worker's queue, or the Extension worker's (issue #1077).
    other_name = "the Extension worker's queue"
    other_queue = smarter_settings.app_extensions_tasks_celery_task_queue
    if smarter_settings.is_extension_worker:
        other_name = "the tool worker's queue"
        other_queue = smarter_settings.app_tools_tasks_celery_task_queue
    cache_key = f"{settings.CACHE_KEY_PREFIX}:1:{CACHE_CHECK_KEY}"
    probes: list[tuple[str, RedisProbe]] = [
        ("read the operational queue", lambda: broker.llen(operational_queue)),
        ("read the infrastructure queue", lambda: broker.llen(infrastructure_queue)),
        (f"read {other_name}", lambda: broker.llen(other_queue)),
        ("read the routing of its own queue", lambda: broker.smembers(f"_kombu.binding.{own_queue}")),
        ("read the other workers' unacknowledged messages", lambda: broker.hlen("unacked")),
        ("read RedBeat's schedule", lambda: broker.exists("redbeat::schedule")),
        ("read the cache", lambda: cache.exists(cache_key)),
        ("read the sessions", lambda: sessions.exists(SESSION_KEY_PROBE)),
        (
            "read a tool call's key without claiming it",
            lambda: cache.exists(call_key_name(own_queue, CALL_KEY_PROBE)),
        ),
        (f"read the call keys of {other_name}", lambda: cache.exists(call_key_name(other_queue, CALL_KEY_PROBE))),
        ("list the keys", lambda: broker.scan(0, count=1)),
        ("list the pub/sub channels", broker.pubsub_channels),
    ]
    return probes


def tool_worker_redis_breaches(probes: Sequence[tuple[str, RedisProbe]]) -> list[str]:
    """
    Run the probes, and return those that Redis did not refuse.

    :param probes: The probes, from :func:`tool_worker_redis_probes`.
    :returns: The description of each probe that Redis did not refuse with ``NOPERM``. A probe that fails for another
        reason, e.g. a lost connection, is logged and included, because the ACL was not confirmed.
    """
    breaches = []
    for description, probe in probes:
        try:
            probe()
        except NoPermissionError:
            continue
        except RedisError as e:
            logger.warning("Whether the tool worker can %s could not be checked: %s", description, error_description(e))
        breaches.append(description)
    return breaches


def redis_client(url: str) -> Redis:
    """
    Return a Redis client whose timeouts are :data:`STARTUP_CHECK_TIMEOUT`.

    :param url: The Redis URL, including its credentials and the number of the database.
    :returns: The client, which connects at its first command.
    """
    client = Redis.from_url(url, socket_timeout=STARTUP_CHECK_TIMEOUT, socket_connect_timeout=STARTUP_CHECK_TIMEOUT)
    return client


def check_tool_worker_redis() -> bool:
    """
    Verify that the tool worker's Redis user can read its own queue, and nothing else of the platform (ADR-030).

    The tool worker needs access to Redis, to receive its tasks and to read the archives of Extensions. If it connected
    as Redis's ``default`` user, code in the tool worker, including that of an Extension, could queue a task for the
    infrastructure worker, which has the Kubernetes and IAM roles, or read every user's session. It therefore has a user
    of its own, ``tools``. The check attempts each forbidden operation (:func:`tool_worker_redis_probes`), and logs
    whether Redis refused it.

    The check also runs in docker-compose, whose Redis defines the same user.

    :returns: True if the tool worker can read its own queue, and Redis refused every probe.
    """
    username = smarter_settings.subsystem_redis_username
    if not username:
        logger.error(
            "ADR-030 breach: the tool worker authenticates to Redis as its default user, which may read every "
            "queue and session. Set SMARTER_SUBSYSTEM_REDIS_USERNAME and its password: see the Helm chart's "
            "smarter.toolsEnv."
        )
        return False
    broker = redis_client(settings.CELERY_BROKER_URL)
    cache = redis_client(str(settings.CACHES["default"]["LOCATION"]))
    sessions = redis_client(str(settings.CACHES["sessions"]["LOCATION"]))
    worker = tool_worker_name()
    own_queue = smarter_settings.tool_worker_queue
    try:
        broker.llen(own_queue)
    except RedisError as e:
        logger.warning(
            "The %s's Redis user %s can't read its own queue, %s: %s. Tool calls will not run.",
            worker,
            username,
            own_queue,
            error_description(e),
        )
        return False
    logger.info("The %s's Redis user %s reads its own queue, %s.", worker, username, own_queue)
    probes = tool_worker_redis_probes(broker, cache, sessions)
    breaches = tool_worker_redis_breaches(probes)
    for description, _probe in probes:
        if description in breaches:
            logger.error(
                "ADR-030 breach: the %s's Redis user %s can %s. Check the Redis ACL in the Helm "
                "chart's redis.master.preExecCmds.",
                worker,
                username,
                description,
            )
        else:
            logger.info("ADR-030 confirmed: the %s's Redis user %s can't %s.", worker, username, description)
    if breaches:
        return False
    logger.info("The %s's Redis user %s reaches only its own keys.", worker, username)
    return True


def log_tool_worker_readiness(results: dict[str, bool], tasks: Sequence[str], queue: str) -> bool:
    """
    Summarize the tool worker's startup checks in one final log line.

    Each check logs lines of its own. The summary gives an operator a single line to search for. It names the tasks that
    the worker runs and the queue that it consumes. The tasks come from the worker's own registry, after
    :func:`smarter.lib.celery_conf.restrict_worker_tasks` has removed the others, rather than from the settings.

    Outside Kubernetes, :func:`check_tool_worker_isolation` is skipped, and the summary states that the isolation was
    not checked.

    :param results: The result of each check, by name, from :func:`run_startup_checks`. If it is empty, because the
        checks did not run, nothing is logged.
    :param tasks: The names of the tasks that the worker runs.
    :param queue: The name of the queue that the worker consumes.
    :returns: True if the checks ran and all of them passed.
    """
    if not results:
        return False
    failed = []
    for name, passed in results.items():
        if not passed:
            failed.append(name)
    worker = tool_worker_name()
    purpose = "tool calls"
    if smarter_settings.is_extension_worker:
        purpose = "Extensions' code, each call in a process of its own"
    if failed:
        logger.error(
            "Startup checks failed: the %s is NOT correctly configured to run %s (%s). It still takes them from "
            "%s: see the errors above.",
            worker,
            purpose,
            ", ".join(sorted(failed)),
            queue,
        )
        return False
    isolation = "It is isolated (ADR-038)"
    if not os.environ.get("KUBERNETES_SERVICE_HOST"):
        isolation = "Its isolation (ADR-038) is checked only in Kubernetes"
    logger.info(
        "Startup checks passed: the %s is correctly configured to run %s. %s, its Redis user reaches only its "
        "own keys (ADR-030), and it runs only %s, from %s.",
        worker,
        purpose,
        isolation,
        ", ".join(tasks),
        queue,
    )
    return True


# ------------------------------------------------------------------------------
# the lists, and the runner
# ------------------------------------------------------------------------------
WEB_SERVER_CHECKS: tuple[StartupCheck, ...] = (check_database, check_cache, check_broker, check_kubernetes)
"""The checks of the web server, which uses the database, the cache, the Celery broker and Kubernetes."""

WORKER_CHECKS: tuple[StartupCheck, ...] = (check_database, check_cache, check_kubernetes)
"""The checks of an ordinary Celery worker.

The broker is not among them, because Celery verifies it itself.
"""

TOOL_WORKER_CHECKS: tuple[StartupCheck, ...] = (check_tool_worker_isolation, check_tool_worker_redis)
"""
The checks of the tool worker, which verify that it cannot reach what it must not.

It has no access to the database and Kubernetes, so the checks of the other servers do not apply to it.
"""


def run_startup_checks(checks: Sequence[StartupCheck]) -> dict[str, bool]:
    """
    Run a list of startup checks, in the first of the server's worker processes only.

    A check that raises an exception is logged by :func:`error_description`, and counts as failed, so that no check can
    prevent the server from starting.

    :param checks: The checks, e.g. :data:`WEB_SERVER_CHECKS`.
    :returns: Whether each check passed, by the name of its function. The dict is empty if the checks did not run, i.e.
        in the unit tests and in every worker process but the first.
    """
    results: dict[str, bool] = {}
    if running_unit_tests():
        return results
    if not is_first_worker("startup-checks"):
        return results
    for check in checks:
        name = check.__name__
        try:
            passed = check()
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.warning("%s could not run: %s", name, error_description(e))
            passed = False
        results[name] = passed
    return results


def run_worker_startup_checks(tasks: Sequence[str]) -> dict[str, bool]:
    """
    Run the startup checks of a Celery worker, which depend on the kind of worker.

    A worker that has no database access (``smarter_settings.database_unavailable``) is the tool worker or the Extension
    worker. It runs :data:`TOOL_WORKER_CHECKS`, and then logs a summary with :func:`log_tool_worker_readiness`. Every
    other worker runs :data:`WORKER_CHECKS`.

    The receiver of :data:`smarter.lib.celery_conf.worker_starting` calls this function when the worker starts.

    :param tasks: The names of the tasks that the worker runs, without Celery's own.
    :returns: Whether each check passed, by name, as :func:`run_startup_checks` returns them.
    """
    if not smarter_settings.database_unavailable:
        results = run_startup_checks(WORKER_CHECKS)
        return results
    results = run_startup_checks(TOOL_WORKER_CHECKS)
    log_tool_worker_readiness(results, tasks, smarter_settings.tool_worker_queue)
    return results


__all__ = [
    "TOOL_WORKER_CHECKS",
    "WEB_SERVER_CHECKS",
    "WORKER_CHECKS",
    "can_connect",
    "check_broker",
    "check_cache",
    "check_database",
    "check_kubernetes",
    "check_tool_worker_isolation",
    "check_tool_worker_redis",
    "credential_variables",
    "error_description",
    "kubernetes_credentials",
    "kubernetes_problem",
    "log_tool_worker_readiness",
    "run_startup_checks",
    "run_worker_startup_checks",
    "redis_client",
    "tool_worker_name",
    "tool_worker_forbidden_targets",
    "tool_worker_redis_breaches",
    "tool_worker_redis_probes",
]
