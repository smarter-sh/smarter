"""
Celery settings: the broker, the schedule and the limits of the workers.

Smarter does slow work, such as deploying an LLMClient or writing the journal, in Celery tasks, so that a request
doesn't wait for it. The web server publishes a task to a queue in Redis, and a worker executes it. Celery Beat
publishes the periodic tasks, and RedBeat stores their schedule in Redis.

Redis can restart or move to another node at any time. Many of these settings ensure that the workers and Beat then
reconnect by themselves. Each docstring describes the failure that the setting prevents.

:mod:`smarter.lib.celery_conf` creates the Celery app, which reads all settings that begin with ``CELERY_``.
:doc:`ADR-030 </adr/030-task-queues>` describes the queues.
"""

import sys

from smarter.common.conf import smarter_settings

from .cache import CACHE_SOCKET_TIMEOUT, REDIS_HEALTH_CHECK_INTERVAL, local_redis_server

if "collectstatic" in sys.argv:
    CELERY_TASK_ALWAYS_EAGER = True
    """Execute tasks immediately instead of queueing them, because ``collectstatic`` can run without Redis."""

CELERY_BROKER_URL = f"{local_redis_server}/0"
"""
The url of the Celery broker, which is database 0 of the Redis server.

The cache has database 1, and the sessions have database 2. The databases must differ, because ``cache.clear()``, e.g.
in ``manage.py reset_cache``, deletes everything in the database of the cache. The queues and the RedBeat schedule would
otherwise be deleted too.

See: https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/redis.html
"""

CELERY_BROKER_TRANSPORT_OPTIONS: dict[str, int | str] = {
    "socket_timeout": CACHE_SOCKET_TIMEOUT,
    "socket_connect_timeout": 5,
    "socket_keepalive": True,
    "health_check_interval": REDIS_HEALTH_CHECK_INTERVAL,
}
"""
The options of Celery's Redis transport, so that a worker notices that Redis went away, and reconnects.

A worker waits for tasks on one long-lived connection, with a blocking ``BRPOP``. When Redis
restarts on another node without closing that connection, e.g. a spot node that is reclaimed, the
connection is left half-open: without a socket timeout or keepalive, the worker waits on it forever,
logs nothing, and runs no task until it is restarted (issue #940). ``socket_timeout`` turns that wait
into an error that kombu handles by reconnecting. It must stay above the ``BRPOP`` timeout, 1 second
by default. TCP keepalive and the health check find dead connections sooner.

It is also the longest that publishing a task waits for Redis, e.g. while Redis drops packets, so it is
:data:`~smarter.settings.base.cache.CACHE_SOCKET_TIMEOUT`, the cache's own limit, not 30 seconds: the app server queues
tasks on a request's path, which then waits that long (issue #1096). See
:func:`smarter.lib.celery_conf.publish.delay_through_breaker`.

See: https://docs.celeryq.dev/en/stable/userguide/configuration.html#broker-transport-options
"""

if smarter_settings.database_unavailable:
    # the tool worker's queue, or the Extension worker's (app_tools_worker_queue).
    tools_queue = smarter_settings.tool_worker_queue
    CELERY_BROKER_TRANSPORT_OPTIONS = {
        **CELERY_BROKER_TRANSPORT_OPTIONS,
        "unacked_key": f"{tools_queue}.unacked",
        "unacked_index_key": f"{tools_queue}.unacked_index",
        "unacked_mutex_key": f"{tools_queue}.unacked_mutex",
    }
    del tools_queue
# In the tool worker, kombu keeps its messages in flight under its queue's name, not in the unacked hash
# that every other worker shares. That hash holds every queue's messages, and a worker that starts restores
# them to their queues, so a tool worker that could write it could plant a message that another worker then
# restores to the infrastructure queue. With these keys, its Redis ACL user (ADR-030, rule 8) touches
# nothing outside its own queue's prefix. Only consumers read them: the app, which sends the tool worker's
# tasks, needs nothing.

CELERY_REDBEAT_REDIS_URL = CELERY_BROKER_URL
"""
The Redis url of RedBeat, the scheduler of Celery Beat: the broker's.

RedBeat 2.5.0 no longer falls back to the broker url, so it is set explicitly (issue #945).
Settings modules that change :data:`CELERY_BROKER_URL` set it again.

See: https://redbeat.readthedocs.io/en/latest/config.html
"""

CELERY_REDBEAT_REDIS_OPTIONS = {
    "socket_timeout": 30,
    "socket_connect_timeout": 5,
    "socket_keepalive": True,
    "health_check_interval": REDIS_HEALTH_CHECK_INTERVAL,
}
"""
The options of RedBeat's Redis connection, the scheduler of Celery Beat.

Like :data:`CELERY_BROKER_TRANSPORT_OPTIONS`: after a Redis restart, Beat's stale connection made
the extension of its lock fail with ``Broken pipe``, which crashed Beat (issue #940). The health
check reconnects it first.

See: https://redbeat.readthedocs.io/en/latest/config.html
"""

CELERY_BEAT_MAX_LOOP_INTERVAL = 30
"""
The longest time, in seconds, that Celery Beat sleeps between two ticks.

Beat extends RedBeat's lock once per tick, and a Beat that waits for the lock tries again after
this interval. Celery's default is 300 seconds.

See: https://docs.celeryq.dev/en/stable/userguide/configuration.html#beat-max-loop-interval
"""

CELERY_REDBEAT_LOCK_TIMEOUT = 5 * CELERY_BEAT_MAX_LOOP_INTERVAL
"""
The time, in seconds, that RedBeat's lock lives unless Beat extends it.

When Beat crashes while Redis is unreachable, it can't release its lock, and the restarted Beat
waits until the lock expires. With RedBeat's default of five times Celery's 300-second loop
interval, no periodic task ran for 25 minutes after a Redis restart (issue #964). The lock must
outlast :data:`CELERY_BEAT_MAX_LOOP_INTERVAL`, because Beat extends it once per tick. With one
Beat replica, it only keeps two Beats from overlapping during a rollout.

See: https://redbeat.readthedocs.io/en/latest/config.html
"""

CELERY_TASK_TIME_LIMIT = 30 * 60
"""
The longest that one run of a Celery task may take, in seconds: 30 minutes, after which Celery kills it.

It is a safety net, not a budget. No task waits by sleeping (ADR-030, rule 2): one that waits for something
outside Smarter, e.g. DNS propagation, a certificate's issue or a server's start, checks once and queues
itself again with a countdown, so that it never holds a worker process while it waits.

See: https://docs.celeryq.dev/en/stable/userguide/configuration.html#std:setting-task_time_limit
"""

CELERY_TASK_IGNORE_RESULT = True
"""
Store no task's result, unless the task asks to.

Only the tool runner's task, ``run_tool_call``, returns a result that its caller waits for (ADR-038),
and it sets ``ignore_result=False``. Every other task is fire and forget, and storing its result would
only fill Redis.
"""

CELERY_RESULT_EXPIRES = 300
"""
Seconds to keep a task's result in the result backend.

The tool runner waits for its result for the tool call's timeout, at most a few minutes, so five
minutes is enough. The result backend is the broker's Redis: see :mod:`smarter.lib.celery_conf`.
"""

CELERY_WORKER_CANCEL_LONG_RUNNING_TASKS_ON_CONNECTION_LOSS = True
"""
Cancel running tasks with late acknowledgement when a worker loses its broker connection.

Such a task can't be acknowledged once the connection is gone, so the broker redelivers it,
and cancelling it keeps it from running twice. True is Celery 6's default. Celery 5 warns
on every lost connection while it is False, e.g. during a Redis restart. Smarter's tasks
don't use late acknowledgement, so this changes no task's behavior.

See: https://docs.celeryq.dev/en/stable/userguide/configuration.html#worker-cancel-long-running-tasks-on-connection-loss
"""

CELERY_WORKER_PREFETCH_MULTIPLIER = 1
"""
How many messages each worker process reserves from its queue: one, the message it is about to run.

Celery's default is 4. A pod of 4 processes then holds up to 16 messages that have already left Redis's list,
and those reserved behind a long task wait for it, even while another pod, or a new replica, is idle. The
queue's length also stops counting them, which is the metric that #1097 scales the workers on. With 1, a
message stays in Redis until a process is free to run it, so any free process of any pod takes it.

The cost is one round trip to Redis per task, which is nothing beside a task's own work. The pool already
gives a task only to an idle process: ``-O default`` is the fair strategy (``SCHED_STRATEGY_FAIR``) in Celery 5.

See: https://docs.celeryq.dev/en/stable/userguide/optimizing.html#prefetch-limits
"""

CELERY_WORKER_HIJACK_ROOT_LOGGER = False
"""
Keep Celery from replacing the handlers of the root logger.

The workers thus log in the format of :data:`smarter.settings.base.logs.LOGGING`, like all other processes.

See: https://docs.celeryq.dev/en/stable/userguide/configuration.html#std:setting-worker_hijack_root_logger
"""
