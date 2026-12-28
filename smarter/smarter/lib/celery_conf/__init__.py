"""
The Celery app of the Smarter platform.

The app is configured by the Django settings with the prefix ``CELERY_``, and loads the ``tasks`` modules of the
installed Django apps.

Each worker unregisters the tasks that it isn't meant to run (ADR-030, rule 6). The tool worker,
``smarter-worker-tools``, and the Extension worker keep only :func:`tool_worker_tasks`. The other workers keep only the
tasks of the queues that they consume. See :func:`restrict_worker_tasks`.
"""

import gc
import logging
from collections.abc import Sequence

from celery import Celery
from celery.signals import worker_init, worker_process_init
from django.dispatch import Signal

APP = Celery("smarter")
"""The Celery app of the Smarter workers and Celery Beat."""
APP.conf.task_protocol = 1
# Using a string here means the worker doesn't have to serialize
# the configuration object to child processes.
APP.config_from_object("django.conf:settings", namespace="CELERY")


def set_redbeat_conf(app: Celery) -> None:
    """
    Add RedBeat's settings to the app's configuration without the ``CELERY_`` prefix.

    RedBeat looks up ``redbeat_redis_url``, ``redbeat_redis_options`` and ``redbeat_lock_timeout`` by these exact names,
    and so doesn't find the prefixed settings.

    :param app: The Celery app.
    """
    # pylint: disable=import-outside-toplevel
    from django.conf import settings

    app.conf.redbeat_redis_url = settings.CELERY_REDBEAT_REDIS_URL
    app.conf.redbeat_redis_options = settings.CELERY_REDBEAT_REDIS_OPTIONS
    app.conf.redbeat_lock_timeout = settings.CELERY_REDBEAT_LOCK_TIMEOUT


set_redbeat_conf(APP)


def set_result_backend(app: Celery) -> None:
    """
    Use the broker as the result backend, unless another one is configured.

    The tool runner, ``smarter.apps.backoffice.llmtool.runner``, waits for the result of ``run_tool_call``. The results
    of other tasks aren't stored, because of ``CELERY_TASK_IGNORE_RESULT``.

    :param app: The Celery app.
    """
    if not app.conf.result_backend:
        app.conf.update(result_backend=app.conf.broker_url)


set_result_backend(APP)


def configure_tool_worker(app: Celery) -> None:
    """
    Restrict the tool worker and the Extension worker to consuming their queues.

    These workers connect to Redis as a user whose ACL permits access only to the keys that they need (ADR-030, rule 8).
    Two features of Celery require more:

    - **Queue declaration** writes to ``_kombu.binding.<queue>``, which determines the queues to which the app's tasks
      are routed. A compromised worker with this permission could redirect tool calls, and the credentials in them, to
      another queue. The queues are therefore configured with ``no_declare``, and are declared by the app when it sends
      a task.
    - **Remote control** (``celery inspect`` and ``celery control``) uses fanout exchanges, and is disabled. Mingle,
      gossip and heartbeats are disabled on the worker's command line. The liveness probe checks the worker's process
      instead of sending a ping.

    The configuration applies only if ``smarter_settings.database_unavailable`` is set.

    :param app: The Celery app.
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
    Logging filter that removes the arguments and results of tasks from Celery's log records.

    In the tool worker, the arguments of a task are a tool call with its credentials, and the result is the output of
    the tool. Celery logs the result of each successful task, and the arguments of each failed one. At DEBUG level, its
    pool also logs the message of each task, which contains the arguments. These records are dropped.
    """

    HIDDEN = "(hidden)"
    """The placeholder for a removed value."""

    def filter(self, record: logging.LogRecord) -> bool:
        """
        Remove the task data from a record.

        :param record: The log record.
        :returns: False if the record is the pool's copy of a task message, otherwise True.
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
"""The Celery loggers whose records can contain the arguments or result of a task."""


def hide_tool_calls_from_logs(**kwargs) -> None:
    """
    Add :class:`HideTaskDataFilter` to Celery's loggers in the tool worker and the Extension worker.

    Connected to both ``worker_init`` and ``worker_process_init``, so that the filter also applies in the processes of
    the pool.

    :param kwargs: The arguments of the signal, which are unused.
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
"""The prefix of the names of Celery's built-in tasks, e.g. ``celery.chord_unlock``, which every worker keeps."""


def declared_tool_worker_tasks() -> dict[str, tuple[str, ...]]:
    """
    Return the tasks that each app declares for the tool worker.

    An app declares them in the ``tool_worker_tasks`` attribute of its
    :class:`~smarter.apps.core.platform.app_config.SmarterAppConfig`.

    :returns: The names of the tasks, keyed by the package of the app. Apps without such tasks are omitted.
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
    Return the names of the tasks that the tool worker runs (ADR-038).

    :returns: The tasks of all apps in :func:`declared_tool_worker_tasks`.
    """
    retval: list[str] = []
    for task_names in declared_tool_worker_tasks().values():
        retval.extend(task_names)
    return retval


def task_packages() -> list[str]:
    """
    Return the packages whose ``tasks`` modules the Celery app imports.

    These are the packages of all installed Django apps. The tool worker runs third-party code, and imports only the
    packages that declare a task for it. Celery calls the function when the app is finalized, after Django has been set
    up.

    :returns: The dotted names of the packages.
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
    Unregister all tasks of the app except the given ones and Celery's built-in tasks.

    The worker then rejects messages for any other task, regardless of the queue on which they arrive.

    :param app: The Celery app.
    :param kept: The names of the tasks to keep.
    :returns: The names of the unregistered tasks, sorted.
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
    Unregister all tasks of the app except :func:`tool_worker_tasks` and Celery's built-in tasks.

    Although the tool worker loads only the packages in :func:`task_packages`, Django's app loading imports the tasks of
    other apps, such as those that deploy LLMClients or write DNS records. The tasks to keep are listed explicitly, and
    not selected by queue, because the Extension worker runs ``run_tool_call`` from a queue that the task doesn't
    declare.

    :param app: The Celery app.
    :returns: The names of the unregistered tasks, sorted.
    :raises SmarterConfigurationError: If no app declares a task for the tool worker, or a declared task isn't
        registered.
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
    Return the names of the queues that the worker consumes.

    These are the queues of its ``-Q`` option, or else the app's default queue. They are available when the worker sends
    ``worker_init``.

    :param app: The Celery app of the worker.
    :returns: The names, sorted.
    """
    consume_from = app.amqp.queues.consume_from
    names = sorted(consume_from.keys())
    return names


def queue_task_names(app: Celery, queue_names: Sequence[str]) -> list[str]:
    """
    Return the names of the tasks that are sent to the given queues.

    The queue of a task is that of its decorator, ``@app.task(queue=...)``, or else the app's default queue. Celery's
    built-in tasks are omitted.

    :param app: The Celery app.
    :param queue_names: The names of the queues.
    :returns: The names of the tasks, sorted.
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
    Unregister all tasks of the app except those of the worker's queues and Celery's built-in tasks.

    Django's app loading registers the tasks of all apps in every worker. Without this restriction, a worker would run
    any task that is placed on its queue: for example, an operational task on the infrastructure queue would run with
    the permissions of the infrastructure worker (ADR-030, rule 6).

    :param app: The Celery app of the worker.
    :returns: The names of the unregistered tasks, sorted.
    :raises SmarterConfigurationError: If no task belongs to the worker's queues, e.g. because the worker was started
        without ``-Q``.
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
    Unregister the tasks that the worker isn't meant to run (ADR-030, rule 6).

    The tool worker and the Extension worker use :func:`keep_only_tool_worker_tasks`, and all other workers
    :func:`keep_only_queue_tasks`.

    Connected to ``worker_init``, which a worker sends after it has selected its queues and before its pool forks.
    Processes that only send tasks don't send this signal, and keep all tasks.

    :param kwargs: The arguments of the signal, which are unused.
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
Signal that is sent when a Celery worker starts, with which apps can verify the worker's dependencies.

The argument ``tasks`` contains the names of the tasks that the worker runs, without Celery's built-in tasks. The signal
is sent by :func:`send_worker_starting` in the main process of the worker. Connect receivers in ``AppConfig.ready()``.
For an example, see :func:`smarter.apps.core.infrastructure.startup.run_worker_startup_checks`.
"""


def worker_task_names(app: Celery) -> list[str]:
    """
    Return the names of the registered tasks, without Celery's built-in tasks.

    :param app: The Celery app.
    :returns: The names, sorted.
    """
    retval = []
    for name in sorted(app.tasks.keys()):
        if not name.startswith(CELERY_BUILTIN_TASK_PREFIX):
            retval.append(name)
    return retval


def send_worker_starting(**kwargs) -> None:
    """
    Send :data:`worker_starting`.

    Connected to ``worker_init`` after :func:`restrict_worker_tasks`, so that only the worker's own tasks are reported,
    and before :func:`freeze_imported_objects`, so that objects that the receivers import are frozen as well.

    :param kwargs: The arguments of the signal, which are unused.
    """
    tasks = worker_task_names(APP)
    worker_starting.send(sender=APP.__class__, tasks=tasks)


worker_init.connect(send_worker_starting, weak=False)


def freeze_imported_objects(**kwargs) -> int:
    """
    Exclude the objects that exist before the pool forks from garbage collection.

    The processes of a prefork pool initially share the memory of the main process, about 400 MiB. The garbage collector
    modifies each object that it examines, which causes the operating system to copy the memory pages of these objects.
    :func:`gc.freeze` moves them to a permanent generation that the collector ignores, so the pages remain shared.
    Objects that are created later are collected as usual.

    Connected to ``worker_init`` as the last receiver, so that all imports are included.

    :param kwargs: The arguments of the signal, which are unused.
    :returns: The number of frozen objects.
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
