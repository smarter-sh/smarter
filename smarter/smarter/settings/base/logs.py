"""
Logging settings: the format, the destinations and the levels of the log.

All processes of the platform log to the console, which Kubernetes collects, and to Redis, from which the web console
displays the log. :data:`LOGGING` describes the configuration in detail. It is applied when this module is imported, so
that the remaining settings modules already log in the same format.

Users can see the log in the web console, so log messages must not contain credentials or personal data. Some of the
formatters and filters mask such values.
"""

from logging import config as logging_config

from smarter.common.conf import smarter_settings
from smarter.lib import logging

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {
            "class": "smarter.lib.logging.formatters.SmarterFormatter",
            "format": logging.LOG_FORMAT,
            "datefmt": logging.LOG_DATE_FORMAT,
        },
        # uvicorn's access log, without the client's address and port. AccessFormatter splits the
        # record's arguments into request_line and status_code, so it works only on uvicorn.access
        # records: don't give it to a handler that sees other loggers.
        "access": {
            "()": "smarter.lib.logging.access_formatter.SmarterAccessFormatter",
            "fmt": '%(asctime)s %(levelname)s "%(request_line)s" %(status_code)s',
            "datefmt": logging.LOG_DATE_FORMAT,
            "use_colors": False,
        },
    },
    "filters": {
        "health_check": {
            "()": "smarter.lib.logging.filters.HealthCheckFilter",
        },
        "asyncio_shielded_cancel": {
            "()": "smarter.lib.logging.filters.AsyncioShieldedCancelFilter",
        },
        "access_log_query": {
            "()": "smarter.lib.logging.filters.AccessLogQueryFilter",
        },
    },
    "handlers": {
        "default": {
            "level": smarter_settings.log_level_name,
            "class": "logging.StreamHandler",
            "formatter": "standard",
        },
        "uvicorn": {
            "level": smarter_settings.log_level_name,
            "class": "logging.StreamHandler",
            "formatter": "access",
        },
        "redis": {
            # every level, so that Smarter Chat's Sandbox mode can stream DEBUG records. The log
            # stream filters them by level. See stream_user_logs().
            "level": "DEBUG",
            "class": "smarter.lib.logging.RedisLogHandler",
            "formatter": "standard",
        },
    },
    "root": {
        "handlers": ["default", "redis"],
        "level": "DEBUG",
    },
    "loggers": {
        "asyncio": {
            "filters": ["asyncio_shielded_cancel"],
            "propagate": True,
        },
        "uvicorn.access": {
            "handlers": ["uvicorn"],
            "filters": ["access_log_query", "health_check"],
            "level": smarter_settings.log_level_name,
            "propagate": False,
        },
        "celery": {
            "level": smarter_settings.log_level_name,
            "propagate": True,
        },
        "celery.task": {
            "level": smarter_settings.log_level_name,
            "propagate": True,
        },
        **{name: {"level": "WARNING", "propagate": True} for name in logging.QUIET_LOGGERS},
        "django.db.backends": {
            "level": "INFO",
            "propagate": True,
        },
    },
}
"""
The logging configuration of all processes of the platform.

It is a dictionary for :func:`logging.config.dictConfig`. A logger receives a message, its filters discard or mask it,
and its handlers send it to a destination in the format of their formatter.

Formatters
----------
standard
    Timestamp, log level and message, e.g. ``[2026-11-21 18:37:08] INFO smarter.apps...``.
    Used by the default and redis handlers. :class:`smarter.lib.logging.formatters.SmarterFormatter`
    masks chat session keys in the message and its traceback.
access
    :class:`smarter.lib.logging.access_formatter.SmarterAccessFormatter`, uvicorn's own formatter with
    chat session keys masked, for the uvicorn handler: timestamp, log
    level, request line and status, e.g. ``[2026-11-21 18:37:24] INFO "POST /api/web/... HTTP/1.1"
    200 OK``. It leaves out the client's address and port, which behind the ingress are the
    ingress's own. It works only on ``uvicorn.access`` records.

Filters
-------
health_check
    Uses :class:`smarter.lib.logging.filters.HealthCheckFilter` to suppress log entries
    for health check endpoints (e.g., /healthz/, /readiness/).
asyncio_shielded_cancel
    Uses :class:`smarter.lib.logging.filters.AsyncioShieldedCancelFilter` to suppress
    asyncio's ``CancelledError exception in shielded future`` error, which a client
    that disconnects in the middle of a request causes under uvicorn.
access_log_query
    Uses :class:`smarter.lib.logging.filters.AccessLogQueryFilter` to mask the sensitive
    query parameters, such as a chat's ``session_key``, in uvicorn's access log.

Handlers
--------
default
    Console handler (logging.StreamHandler) for standard output. Uses the 'standard'
    formatter. Log level is set by ``smarter_settings.log_level_name``.
uvicorn
    Console handler for uvicorn's access log only. Uses the 'access' formatter.
redis
    Custom handler (:class:`smarter.lib.logging.RedisLogHandler`) for sending logs
    to Redis, for the web console's log viewer and the workbench's Server Logs tab.
    Uses the 'standard' formatter. Its level is DEBUG, whatever
    ``smarter_settings.log_level_name`` is: the log stream,
    :func:`smarter.apps.backoffice.console.views.terminal_emulator.api.streams.stream_user_logs`,
    sends DEBUG records only when they are asked for, as Smarter Chat's Sandbox mode
    does, and otherwise only the records at ``smarter_settings.log_level_name`` and above.

Root Logger
-----------
Handlers: ['default', 'redis']
Level: DEBUG, so that the redis handler receives DEBUG records. Each handler
filters by its own level, so the console's output is unchanged.

Loggers
-------
asyncio
    Propagates to the root logger, with the asyncio_shielded_cancel filter.
uvicorn.access
    The uvicorn handler only, with the access_log_query filter, which masks a session key in
    the request's query string, and the health_check filter, which drops the health check
    requests. Both are on the logger, not the handler, so they apply before any handler sees
    the record.
celery, celery.task
    Both propagate to the root logger and use the same log level as the rest
    of the application.
boto3, botocore
    WARNING. Their INFO records (``Found credentials in environment variables.``, on
    every AWS client) and their DEBUG records (every request and response) say nothing
    an operator needs, and the root logger's DEBUG level would otherwise send them all
    to the redis handler.
httpx, httpcore
    WARNING. httpx logs every request at INFO (``HTTP Request: POST https://... "HTTP/1.1 200 OK"``),
    without Smarter's origin prefix, and the LLM provider SDKs make every request through it.
    Smarter's own receivers already log each provider call, with its context.
openai, langchain
    WARNING. At DEBUG the openai SDK logs ``Request options: {...}``, the whole request
    including the chat's messages, which would put users' prompts in the log that the web
    console streams (the SDK redacts only the API key header). Smarter's receivers log each
    provider call without its content.
urllib3, kombu, amqp, websockets, PIL, redis
    WARNING. Their DEBUG records (connections, Celery's broker traffic, frames, image
    plugins, redis-py's ``Failed to enable maintenance notifications`` on every connection)
    are noise, and the root logger's DEBUG level would otherwise send them all to
    the redis handler.
django.db.backends
    INFO. With ``DEBUG = True`` Django logs every SQL query at DEBUG, with its parameters.

Log Level
---------
The log level for the console handlers, and for the celery and uvicorn.access loggers,
is dynamically set by ``smarter_settings.log_level_name`` (e.g., 'INFO', 'DEBUG', 'WARNING').
The root logger and the redis handler are always DEBUG.

References
----------
- Django logging documentation: https://docs.djangoproject.com/en/6.0/topics/logging/
- Python logging documentation: https://docs.python.org/3/library/logging.config.html#logging-config-dictschema
"""

logging_config.dictConfig(LOGGING)
