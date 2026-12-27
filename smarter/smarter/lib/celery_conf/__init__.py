"""
The Smarter platform's Celery app.

It is configured from the Django settings whose names start with ``CELERY_``, and finds the
``tasks`` modules of every installed Django app. Each worker then registers only its own tasks
(ADR-030, rule 6): the tool worker, ``smarter-worker-tools``, and the Extension worker only
:func:`tool_worker_tasks`, and every other worker only the tasks of the queues it consumes
(:func:`restrict_worker_tasks`).
"""

import gc
import logging
from collections.abc import Sequence

from celery import Celery
from celery.signals import worker_init, worker_process_init
from django.dispatch import Signal

APP = Celery("smarter")
"""The Celery app that the Smarter workers and Celery Beat run."""
APP.conf.task_protocol = 1
# Using a string here means the worker doesn't have to serialize
# the configuration object to child processes.
APP.config_from_object("django.conf:settings", namespace="CELERY")


def set_redbeat_conf(app: Celery) -> None:
    """
    Set RedBeat's settings on the app under their own, unprefixed names.

    RedBeat decides whether ``redbeat_redis_url`` and ``redbeat_redis_options`` are set by looking for
    those exact keys in ``app.conf.keys()``. Under the ``CELERY`` namespace the keys are still
    ``CELERY_REDBEAT_REDIS_URL`` and ``CELERY_REDBEAT_REDIS_OPTIONS``, so it found neither, warned that
    it falls back to the broker's url and transport options, and RedBeat 2.5.0 removes that fallback
    (issue #945). Setting them unprefixed is what RedBeat finds. ``redbeat_lock_timeout`` is set the
    same way (issue #964).

    :param app: The Celery app that Celery Beat runs.
    :returns: None
    """
    # pylint: disable=import-outside-toplevel
    from django.conf import settings

    app.conf.redbeat_redis_url = settings.CELERY_REDBEAT_REDIS_URL
    app.conf.redbeat_redis_options = settings.CELERY_REDBEAT_REDIS_OPTIONS
    app.conf.redbeat_lock_timeout = settings.CELERY_REDBEAT_LOCK_TIMEOUT


set_redbeat_conf(APP)


def set_result_backend(app: Celery) -> None:
    """
    Store task results in the broker's Redis, unless a result backend is configured.

    The tool runner (``smarter.apps.backoffice.llmtool.runner``) waits for the result of ``run_tool_call``, which the
    tool worker returns. The broker's url, as the deployment sets it, e.g. with
    ``DJANGO_CELERY_BROKER_URL``, is read here, after the settings' overrides, so that the results go to
    the same Redis. ``CELERY_TASK_IGNORE_RESULT`` keeps every other task's result out of it.

    :param app: The Celery app.
    :returns: None
    """
    if not app.conf.result_backend:
        app.conf.update(result_backend=app.conf.broker_url)


set_result_backend(APP)


def configure_tool_worker(app: Celery) -> None:
    """
    In the tool worker, consume its queue without declaring it, and take no remote control.

    The tool worker authenticates to Redis as its own ACL user, which may touch only its queue's keys, its
    results and a few cache keys (ADR-030, rule 8). Declaring a queue adds it to kombu's routing set,
    ``_kombu.binding.<queue>``, which the app reads to route each task. A tool worker that could write that
    set could bind its queue's exchange to another queue, such as the infrastructure queue, whose worker
    holds the platform's credentials, and the app would deliver tool calls, with their credentials, there.
    So the queue is ``no_declare``: the app declares it, when it sends the first tool call. The same goes
    for the Extension worker (issue #1077), which runs the same code on the Extensions queue: both queues
    are defined, ``no_declare``, and each worker's ``-Q`` picks its own.

    Remote control (``celery inspect``, ``celery control``), mingle, gossip and heartbeats all go through
    fanout exchanges and pidbox queues, which the ACL user can't reach. The worker turns off remote control
    here, and the others with ``--without-mingle --without-gossip --without-heartbeat`` on its command line.
    Its liveness probe looks for its process instead of pinging it.

    Only the tool worker (``smarter_settings.database_unavailable``): the other workers are unchanged.

    :param app: The Celery app.
    :returns: None
    """
    # pylint: disable=import-outside-toplevel
    from kombu import Exchange, Queue

    from smarter.common.conf import smarter_settings

    if not smarter_settings.database_unavailable:
        return
    queue_names = (
        smarter_settings.app_tools_tasks_celery_task_queue,
        smarter_settings.app_extensions_tasks_celery_task_queue,
    )
    queues = []
    for queue_name in queue_names:
        # the exchange and routing key that Celery gives a queue it creates, as the app does when it sends.
        queue = Queue(queue_name, Exchange(queue_name), routing_key=queue_name, no_declare=True)
        queues.append(queue)
    app.conf.task_queues = queues
    app.conf.worker_enable_remote_control = False


configure_tool_worker(APP)


class HideTaskDataFilter(logging.Filter):
    """
    Keep a task's arguments and result out of Celery's log records.

    Celery logs each task's success with its return value, and passes its arguments, and those of a
    failed task, in the record's ``data``. In the tool worker, the arguments are a tool call, with its
    credentials, and the result is what the tool answered. Its pool also logs, at DEBUG, each task's
    message, which holds the arguments: that record is dropped.
    """

    HIDDEN = "(hidden)"
    """What replaces a hidden value."""

    def filter(self, record: logging.LogRecord) -> bool:
        """
        Hide the task data in a record of Celery's, or drop the record.

        :param record: The record.
        :returns: False for the pool's record of a task's message; otherwise True.
        """
        if record.name == "celery.pool":
            return not str(record.msg).startswith("TaskPool: Apply")
        context = record.args if isinstance(record.args, dict) else None
        for values in (context, getattr(record, "data", None)):
            if isinstance(values, dict):
                for key in ("return_value", "args", "kwargs"):
                    if key in values:
                        values[key] = self.HIDDEN
        return True


TASK_DATA_LOGGERS = ("celery.app.trace", "celery.pool")
"""The loggers whose records can hold a task's arguments or result."""


def hide_tool_calls_from_logs(**kwargs) -> None:
    """
    In the tool worker, keep every task's arguments and result out of Celery's log.

    Connected to ``worker_init`` and ``worker_process_init``, so that the pool's processes have the
    filter too. Only the tool worker (``smarter_settings.database_unavailable``), whose tasks are tool
    calls: the other workers' logs are unchanged.

    :param kwargs: The signal's arguments, unused.
    :returns: None
    """
    # pylint: disable=import-outside-toplevel
    from smarter.common.conf import smarter_settings

    if not smarter_settings.database_unavailable:
        return
    for name in TASK_DATA_LOGGERS:
        task_logger = logging.getLogger(name)
        if not any(isinstance(f, HideTaskDataFilter) for f in task_logger.filters):
            task_logger.addFilter(HideTaskDataFilter())


worker_init.connect(hide_tool_calls_from_logs, weak=False)
worker_process_init.connect(hide_tool_calls_from_logs, weak=False)


CELERY_BUILTIN_TASK_PREFIX = "celery."
"""The prefix of Celery's own tasks, e.g. ``celery.chord_unlock``, which every worker keeps."""


def declared_tool_worker_tasks() -> dict[str, tuple[str, ...]]:
    """
    Return the tasks that each app declares for the tool worker, in ``tool_worker_tasks`` of its app configuration.

    The attribute is defined by :class:`smarter.apps.core.platform.app_config.SmarterAppConfig`. Another
    application's configuration doesn't have it. Django must be set up first.

    :returns: The names of the tasks, by the app's package. An app that declares none is omitted.
    """
    # pylint: disable=import-outside-toplevel
    from django.apps import apps

    retval: dict[str, tuple[str, ...]] = {}
    for config in apps.get_app_configs():
        task_names: tuple[str, ...] = getattr(config, "tool_worker_tasks", ())
        if task_names:
            retval[config.name] = task_names
    return retval


def tool_worker_tasks() -> list[str]:
    """
    Return the names of the only tasks that the tool worker, ``smarter-worker-tools``, runs (ADR-038).

    :returns: The tasks that the apps declare for it: see :func:`declared_tool_worker_tasks`.
    """
    retval: list[str] = []
    for task_names in declared_tool_worker_tasks().values():
        retval.extend(task_names)
    return retval


def task_packages() -> list[str]:
    """
    Name the packages whose ``tasks`` modules the Celery app imports.

    Every installed Django app's, except in the tool worker (``smarter_settings.database_unavailable``),
    which imports only those that declare a task for it. The tool worker runs third parties' code,
    so it imports no more of the platform than it needs. It is called lazily, when the app is
    finalized, after Django is set up.

    :returns: The packages' dotted names.
    """
    # pylint: disable=import-outside-toplevel
    from django.apps import apps

    from smarter.common.conf import smarter_settings

    if smarter_settings.database_unavailable:
        return list(declared_tool_worker_tasks())
    packages = [config.name for config in apps.get_app_configs()]
    return packages


def keep_only_tasks(app: Celery, kept: Sequence[str]) -> list[str]:
    """
    Remove every task from the app's registry except ``kept`` and Celery's own.

    A worker rejects a message for a task that isn't in its registry ("Received unregistered task"), so
    after this it runs nothing but ``kept``, whatever lands on its queue.

    :param app: The Celery app.
    :param kept: The names of the tasks to keep.
    :returns: The names of the tasks removed, sorted.
    """
    registry = app.tasks
    removed = []
    for name in sorted(registry.keys()):
        if name in kept:
            continue
        if name.startswith(CELERY_BUILTIN_TASK_PREFIX):
            continue
        registry.unregister(name)
        removed.append(name)
    return removed


def keep_only_tool_worker_tasks(app: Celery) -> list[str]:
    """
    Remove every task from the app's registry except :func:`tool_worker_tasks` and Celery's own.

    Django's app loading imports many apps' ``tasks`` modules, through their receivers, whatever
    :func:`task_packages` says, and so registers tasks that deploy LLMClients, write DNS records or
    charge accounts. The tool worker must never run them. The tool worker and the Extension worker keep
    this list, rather than the tasks of the queue they consume (:func:`keep_only_queue_tasks`), because the
    Extension worker runs ``run_tool_call`` from the Extensions queue, which the task doesn't declare.

    :param app: The Celery app.
    :returns: The names of the tasks removed, sorted.
    :raises SmarterConfigurationError: If a task of :func:`tool_worker_tasks` isn't registered: the
        worker would run nothing.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.common.exceptions import SmarterConfigurationError

    registry = app.tasks
    task_names = tool_worker_tasks()
    if not task_names:
        raise SmarterConfigurationError("No app declares a task for the tool worker.")
    for name in task_names:
        if name not in registry:
            raise SmarterConfigurationError(f"The tool worker's task {name} is not registered.")
    removed = keep_only_tasks(app, task_names)
    return removed


def consumed_queue_names(app: Celery) -> list[str]:
    """
    Name the queues that this worker consumes, as its ``-Q`` selected them.

    The worker selects its queues before it sends ``worker_init``. Without ``-Q``, it consumes the app's
    default queue.

    :param app: The worker's Celery app.
    :returns: The queues' names, sorted.
    """
    consume_from = app.amqp.queues.consume_from
    names = sorted(consume_from.keys())
    return names


def queue_task_names(app: Celery, queue_names: Sequence[str]) -> list[str]:
    """
    Name the platform's tasks that declare one of the queues, in their ``@app.task(queue=...)``.

    A task that declares no queue is sent to the app's default queue. Celery's own tasks are left out:
    every worker keeps them.

    :param app: The Celery app.
    :param queue_names: The queues.
    :returns: The tasks' names, sorted.
    """
    names = []
    for name in sorted(app.tasks.keys()):
        if name.startswith(CELERY_BUILTIN_TASK_PREFIX):
            continue
        task = app.tasks[name]
        # Celery's Task sets queue from @app.task(queue=...), but its type stubs don't declare it.
        declared_queue = getattr(task, "queue", None)
        if declared_queue is None:
            declared_queue = app.conf.task_default_queue
        if declared_queue in queue_names:
            names.append(name)
    return names


def keep_only_queue_tasks(app: Celery) -> list[str]:
    """
    Remove every task from the app's registry except those of the queues this worker consumes, and Celery's own.

    ADR-030, rule 6. Every worker registers every task, because Django's app loading imports every
    app's ``tasks`` modules. Without this, the queue a task runs in would be routing, not a permission: a
    message for an infrastructure task, e.g. ``delete_default_api``, pushed onto the operational queue
    would run in ``smarter-worker``, and an operational task pushed onto the infrastructure queue would
    run with the Kubernetes Role and the IAM role. After this, ``smarter-worker`` runs only the operational
    queue's tasks, and ``smarter-worker-infrastructure`` only the infrastructure queue's.

    The queues are the worker's own, from its ``-Q`` (:func:`consumed_queue_names`), not from a setting,
    so the registry always matches what the worker takes.

    :param app: The worker's Celery app.
    :returns: The names of the tasks removed, sorted.
    :raises SmarterConfigurationError: If no task declares a queue that the worker consumes: the worker
        would run nothing, e.g. one started without ``-Q``.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.common.exceptions import SmarterConfigurationError

    queue_names = consumed_queue_names(app)
    kept = queue_task_names(app, queue_names)
    if not kept:
        raise SmarterConfigurationError(
            f"No task declares the queues that this worker consumes ({', '.join(queue_names)}): it would run nothing."
        )
    removed = keep_only_tasks(app, kept)
    return removed


def restrict_worker_tasks(**kwargs) -> None:
    """
    Keep only this worker's own tasks in its registry (ADR-030, rule 6).

    The tool worker and the Extension worker (``smarter_settings.database_unavailable``) keep only
    :func:`tool_worker_tasks` (:func:`keep_only_tool_worker_tasks`). Every other worker keeps the tasks of
    the queues it consumes (:func:`keep_only_queue_tasks`), and logs how many it runs.

    Connected to ``worker_init``, which the worker sends after it selects its queues, and before it prints
    its banner and its pool's processes fork, so that they inherit the restricted registry. Only workers
    send it: the app, beat and the Jobs keep every task, which they send.

    :param kwargs: The signal's arguments, unused.
    :returns: None
    """
    # pylint: disable=import-outside-toplevel
    from smarter.common.conf import smarter_settings
    from smarter.lib import logging as smarter_logging

    if smarter_settings.database_unavailable:
        keep_only_tool_worker_tasks(APP)
        return
    removed = keep_only_queue_tasks(APP)
    queue_names = consumed_queue_names(APP)
    kept = queue_task_names(APP, queue_names)
    logger = smarter_logging.getSmarterLogger(__name__)
    logger.info(
        "this worker runs only the %d tasks of %s (ADR-030, rule 6); %d other tasks are unregistered.",
        len(kept),
        ", ".join(queue_names),
        len(removed),
    )


worker_init.connect(restrict_worker_tasks, weak=False)


worker_starting = Signal()
"""
Sent once when a Celery worker starts, so that the apps can check what the worker depends on.

It is sent by :func:`send_worker_starting`, in the worker's main process, after :func:`restrict_worker_tasks` has left
only the worker's own tasks in the registry, and before :func:`freeze_imported_objects`, so that what its receivers
import is frozen too. A receiver gets ``tasks``, the names of the tasks that the worker runs, without Celery's own.
Connect a receiver in an ``AppConfig.ready()``: Celery sets Django up, and so readies every app, before it sends
``worker_init``. The infrastructure app runs its startup checks this way
(:func:`smarter.apps.core.infrastructure.startup.run_worker_startup_checks`).
"""


def worker_task_names(app: Celery) -> list[str]:
    """
    Return the names of the tasks in an app's registry, without Celery's own, in order.

    :param app: The Celery app.
    :returns: The task names.
    """
    retval = []
    for name in sorted(app.tasks.keys()):
        if not name.startswith(CELERY_BUILTIN_TASK_PREFIX):
            retval.append(name)
    return retval


def send_worker_starting(**kwargs) -> None:
    """
    Send :data:`worker_starting`, with the names of the tasks that the worker runs.

    Connected to ``worker_init`` after :func:`restrict_worker_tasks` and before :func:`freeze_imported_objects`.

    :param kwargs: The signal's arguments, unused.
    :returns: None
    """
    tasks = worker_task_names(APP)
    worker_starting.send(sender=APP.__class__, tasks=tasks)


worker_init.connect(send_worker_starting, weak=False)


def freeze_imported_objects(**kwargs) -> int:
    """
    Move every object that the worker's main process holds out of the garbage collector's reach, before the pool forks.

    A prefork pool's processes are forked from the main process once it has imported Django, every app and every task
    module, about 400 MiB, so at first they share its memory pages. But Python's garbage collector writes to each
    object that it scans, and each write copies the object's page into the process that wrote it, so a process that
    collects slowly stops sharing the pages. :func:`gc.freeze` moves the objects to a permanent generation, which no
    collection scans, so the pages stay shared (issue #1118). The objects that a process creates later are collected
    as before.

    It collects first, so that the garbage of the imports isn't kept forever. Connected to ``worker_init`` last, after
    :func:`restrict_worker_tasks` and :func:`send_worker_starting`, whose receivers' imports it freezes too. A worker whose
    pool doesn't fork, e.g. a thread pool, is no worse off: its collections skip the frozen objects.

    :param kwargs: The signal's arguments, unused.
    :returns: The number of objects frozen.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.lib import logging as smarter_logging

    gc.collect()
    gc.freeze()
    frozen = gc.get_freeze_count()
    logger = smarter_logging.getSmarterLogger(__name__)
    logger.info("froze %d objects before the pool forks, so that its processes share them (issue #1118).", frozen)
    return frozen


worker_init.connect(freeze_imported_objects, weak=False)

# Load the task modules of the packages that task_packages() names, when the app is finalized.
APP.autodiscover_tasks(task_packages)

APP.conf.broker_connection_retry_on_startup = True
