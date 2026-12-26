"""
The log service: how staff can read what the platform's servers logged, days or months after the event.

A pod's log disappears with the pod, and Kubernetes replaces pods at every deployment. The Helm chart therefore copies
the logs of the app, the Celery workers, Celery Beat and MariaDB to `Loki <https://grafana.com/oss/loki/>`__, a log
store that keeps them for six months. This module queries that store.

`Grafana Alloy <https://grafana.com/docs/alloy/latest/>`__ collects the lines. It labels each with its ``component``
(the pod's ``app.kubernetes.io/name``, e.g. ``smarter-worker``), its ``pod`` and its ``container``, and redacts email
addresses, IP addresses, tokens, API keys and passwords before the line is stored.

**What it provides**

- :class:`LogService`: the operations, available as :data:`smarter.apps.core.infrastructure.services.infrastructure`
  ``.logs``.
- :class:`LokiLogService`: the implementation for every cloud, because Loki does not depend on one.
  :class:`InMemoryLogService` replaces it in the tests, installed with :func:`configure_logs`.
- :class:`LogQuery`: which lines to read. :class:`LogLine`: a line that was read.
- :class:`LogLevel`, :func:`parse_level` and :func:`at_least`: the severity of a line, which Loki does not store.

**How it works**

For example, a member of staff asks an LLM why emails failed in the last hour:

1. The LLM calls one of the MCPServer's staff-only log tools
   (:mod:`smarter.apps.backoffice.mcpserver.protocol.tools.logs`), which builds a query:

   .. code-block:: python

       from datetime import timedelta

       from smarter.apps.core.infrastructure.services import infrastructure
       from smarter.apps.core.infrastructure.services.logs import LogQuery

       query = LogQuery.last(timedelta(hours=1), components=("smarter-worker",), contains=("email",))
       lines = infrastructure.logs.query(query)

2. :meth:`LogQuery.logql` translates the query to LogQL, the query language of Loki: ``{component=~"smarter-worker"} |~
   "(?i)email"``.
3. :class:`LokiLogService` sends it to Loki, at ``smarter_settings.subsystem_logging_loki_url``, and returns the lines,
   the latest first.

**Rules**

- **A caller cannot write LogQL.** A :class:`LogQuery` consists of separate, validated values, and the service escapes
  each. An LLM that was manipulated by the text of a log line therefore cannot send a query of its own.
- **A query returns at most** :data:`MAX_QUERY_LINES` **lines**, and none older than :data:`LOG_RETENTION`.
- **The service only reads.** Nothing is written to Loki, and nothing is cached.
- **Loki is optional.** Without it, :attr:`LogService.ready` is False, and a query raises
  :class:`~smarter.apps.core.infrastructure.exceptions.InfrastructureNotReadyError`.
"""

import re
from abc import abstractmethod
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import Callable, Literal, Optional, Union

import requests
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from smarter.apps.core.infrastructure.const import InfrastructureServiceNames
from smarter.apps.core.infrastructure.exceptions import LogServiceError
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.unittest import running_unit_tests

from .base import (
    InfrastructureService,
    refuse_in_unit_tests,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.INFRASTRUCTURE_LOGGING])

LOG_RETENTION = timedelta(days=183)
"""How long the log store keeps a line: ``limits_config.retention_period`` in the Helm chart's Loki."""

MAX_QUERY_LINES = 5000
"""The most lines that one query returns: Loki's default ``max_entries_limit_per_query``."""

REQUEST_TIMEOUT = 30
"""
The time to wait for Loki's answer to a query, in seconds.

After it, :class:`LokiLogService` raises :class:`~smarter.apps.core.infrastructure.exceptions.LogServiceError`.
"""

LABEL_VALUE = re.compile(r"^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$")
"""
A Kubernetes name: what a ``component`` or ``pod`` label may be.

Lower-case letters, digits, dots and hyphens, starting and ending with a letter or digit, at most
253 characters. :class:`LogQuery` refuses any other component or pod, before it reaches LogQL.
"""

RE2_SPECIAL = frozenset("\\.+*?()|[]{}^$-")
"""The characters that RE2, the regular expressions of LogQL, gives a meaning, and that :func:`re2_escape` escapes."""


class LogLevel(StrEnum):
    """
    The severity of an event that a server logged, from routine detail to a failure that needs attention.

    A program states the level of each line that it logs: ``debug`` for details that help a developer, ``info`` for
    normal events, ``warning`` for something unexpected that did not stop the work, ``error`` for work that failed, and
    ``critical`` for a failure of the program itself. Staff use the level to find the few lines that matter among many.

    Loki stores only the text of a line, so :func:`parse_level` reads the level from the word in the text. Several words
    can represent one level: MariaDB's ``[Note]`` is ``info``, and ``FATAL`` is ``critical``.

    The values are in lower case because an LLM writes them as arguments of the MCPServer's log tools. The members have
    no order of their own. :data:`LOG_LEVEL_ORDER` defines it, and :func:`at_least` compares two levels.
    """

    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


LOG_LEVEL_PATTERNS: tuple[tuple[LogLevel, re.Pattern], ...] = (
    # the platform's formats, "- ERROR -" and "] ERROR ", Celery's "ERROR/MainProcess", and MariaDB's "[ERROR]".
    (LogLevel.CRITICAL, re.compile(r"\b(CRITICAL|FATAL)\b")),
    (LogLevel.ERROR, re.compile(r"\bERROR\b|\[ERROR\]")),
    (LogLevel.WARNING, re.compile(r"\bWARNING\b|\[Warning\]")),
    (LogLevel.INFO, re.compile(r"\bINFO\b|\[Note\]")),
    (LogLevel.DEBUG, re.compile(r"\bDEBUG\b")),
)
"""
How each level appears in a line's text, the most severe first.

:func:`parse_level` tries them in this order, so that a line that names two levels, e.g.
``ERROR ... WARNING``, takes the more severe one.
"""


LOG_LEVEL_ORDER: tuple[LogLevel, ...] = (
    LogLevel.DEBUG,
    LogLevel.INFO,
    LogLevel.WARNING,
    LogLevel.ERROR,
    LogLevel.CRITICAL,
)
"""The levels from the least to the most severe, by which :func:`at_least` compares them."""

LOG_LEVEL_RE2: dict[LogLevel, str] = {
    LogLevel.DEBUG: r"\bDEBUG\b",
    LogLevel.INFO: r"\bINFO\b|\[Note\]",
    LogLevel.WARNING: r"\bWARNING\b|\[Warning\]",
    LogLevel.ERROR: r"\bERROR\b|\[ERROR\]",
    LogLevel.CRITICAL: r"\bCRITICAL\b|\bFATAL\b",
}
"""
Each level as an RE2 regular expression, for Loki to filter by, as :data:`LOG_LEVEL_PATTERNS` reads it.

Loki matches the expression anywhere in the line, not only near its start, so a filtered query can
return a line whose own level is lower. Callers filter the result again with :func:`at_least`.
"""


def at_least(level: Optional[LogLevel], minimum: LogLevel) -> bool:
    """
    Return whether a level is as severe as a minimum, or more severe.

    :param level: The level of a line, or None if the line names none, e.g. a line of a traceback.
    :param minimum: The least severe level that is accepted, e.g. ``LogLevel.WARNING``.
    :returns: True if the level is the minimum or more severe, in the order of :data:`LOG_LEVEL_ORDER`. False if the
        level is None.
    """
    if level is None:
        return False
    level_rank = LOG_LEVEL_ORDER.index(level)
    minimum_rank = LOG_LEVEL_ORDER.index(minimum)
    return level_rank >= minimum_rank


def parse_level(line: str) -> Optional[LogLevel]:
    """
    Return the level of a log line, which is read from its text.

    Only the first 120 characters are examined. The platform's formats put the level there, and the limit prevents an
    ``INFO`` line whose message mentions "ERROR" further on from being taken for an error.

    :param line: The text of the line.
    :returns: The level, or None if the text names none, e.g. in a line of a traceback.
    """
    head = line[:120]
    for level, pattern in LOG_LEVEL_PATTERNS:
        if pattern.search(head):
            return level
    return None


class LogLine(BaseModel):
    """
    One line that a server of the platform wrote to its log, and which server wrote it.

    For example, ``smarter-worker`` logs that an email was not sent. The log store keeps the text together with the time
    and the names of the pod and the container, and a query returns them as one ``LogLine``. A traceback of twenty lines
    is twenty instances, of which only the first normally names a level.

    The log service creates the instances. Lines are only read, so an instance cannot be changed.

    **Fields**

    - ``timestamp``: the time of the line, in UTC.
    - ``component``: what kind of server wrote the line, e.g. ``smarter`` for the web server or ``mariadb`` for the
      database. A component normally has several pods.
    - ``pod`` and ``container``: exactly which server wrote it.
    - ``line``: the text. Email addresses, IP addresses, tokens, API keys and passwords were redacted before the line
      was stored, so the originals cannot be recovered.

    ``component``, ``pod`` and ``container`` are empty if the store has no such label for the line.
    """

    model_config = ConfigDict(frozen=True)

    timestamp: datetime
    """When the line was written, in UTC."""

    component: str = ""
    """The pod's ``app.kubernetes.io/name``, e.g. ``smarter``, ``smarter-worker`` or ``mariadb``."""

    pod: str = ""
    """The pod's name."""

    container: str = ""
    """The container's name."""

    line: str
    """The line's text, as stored: already redacted."""

    @property
    def level(self) -> Optional[LogLevel]:
        """The level that the text of the line names, or None if it names none.

        See ``parse_level()``.
        """
        return parse_level(self.line)


class LogQuery(BaseModel):
    """
    A question about the platform's logs, such as "which errors did the workers log in the last hour?".

    The MCPServer's log tools and its help desk snapshot create a query from the arguments of a request, and pass it to
    ``LogService.query()``. ``LogQuery.last()`` creates one for the most recent period. For any other period, give
    ``start`` and ``end``:

    .. code-block:: python

        LogQuery.last(timedelta(hours=1), components=("smarter-worker",), min_level=LogLevel.ERROR)

    A line must satisfy every condition of the query. For example, two texts in ``contains`` select the lines that
    contain both.

    Part of a query usually comes from an LLM, and so from text that nobody has checked. Every value is therefore
    validated when the query is created, and escaped when it is translated to Loki's query language. A query cannot be
    changed after that, and an unknown field is refused.

    **Fields**

    - ``start`` and ``end``: the period. A time without a time zone is taken to be UTC. The period cannot start earlier
      than the 183 days for which lines are kept.
    - ``components``: the kinds of server, e.g. ``("smarter", "smarter-worker")``. Empty selects all of them.
    - ``pod``: the name of one pod, or None for every pod.
    - ``contains``: texts that the line must contain, in upper or lower case.
    - ``pattern``: a regular expression, in RE2 syntax, that the line must match, or None.
    - ``min_level``: the least severe level, e.g. ``warning`` for warnings, errors and critical lines. None selects
      every line. Any other value excludes the lines that name no level, such as the rest of a traceback.
    - ``limit``: the maximum number of lines, 200 by default and 5000 at most.
    - ``direction``: which lines to keep if more match, and their order: ``backward`` for the latest first, or
      ``forward`` for the earliest first.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    start: datetime
    """The earliest time, in UTC, within :data:`LOG_RETENTION` of now."""

    end: datetime
    """The latest time, in UTC, later than :attr:`start`."""

    components: tuple[str, ...] = ()
    """The components to read, each a Kubernetes name, or empty for all of them."""

    pod: Optional[str] = None
    """One pod's name, or None for every pod of the components."""

    contains: tuple[str, ...] = ()
    """Texts that every line must contain, case insensitively, each one line of 1 to 200 characters."""

    pattern: Optional[str] = None
    """A regular expression (RE2 syntax) of at most 200 characters, that every line must match, or None."""

    min_level: Optional[LogLevel] = None
    """The least severe level to return, or None for every line."""

    limit: int = Field(default=200, ge=1, le=MAX_QUERY_LINES)
    """The most lines to return, from 1 to :data:`MAX_QUERY_LINES`."""

    direction: Literal["backward", "forward"] = "backward"
    """``backward`` for the latest lines first, ``forward`` for the earliest."""

    @classmethod
    def last(cls, period: timedelta, **kwargs) -> "LogQuery":
        """
        Return a query of the most recent period, e.g. the last hour.

        A period that is longer than the 183 days for which lines are kept is shortened.

        :param period: The length of the period, which ends now.
        :param kwargs: The other fields of the query, e.g. ``components``.
        :returns: The query.
        :raises pydantic.ValidationError: If a field is not valid.
        """
        end = datetime.now(timezone.utc)
        read_period = min(period, LOG_RETENTION)
        start = end - read_period
        query = cls(start=start, end=end, **kwargs)
        return query

    @field_validator("start", "end")
    @classmethod
    def utc(cls, value: datetime) -> datetime:
        """
        Convert a time to UTC, to which a time without a time zone is assumed to belong.

        :param value: The ``start`` or the ``end`` of the query.
        :returns: The time, in UTC.
        """
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @field_validator("components")
    @classmethod
    def valid_components(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        """
        Check that each component is a valid Kubernetes name, which cannot contain LogQL.

        :param value: The components.
        :returns: The components, unchanged.
        :raises ValueError: If a component is not a valid name.
        """
        for component in value:
            if not LABEL_VALUE.match(component):
                raise ValueError(f"{component!r} is not a component name")
        return value

    @field_validator("pod")
    @classmethod
    def valid_pod(cls, value: Optional[str]) -> Optional[str]:
        """
        Check that the pod is a valid Kubernetes name, which cannot contain LogQL.

        :param value: The name of the pod, or None.
        :returns: The name, unchanged.
        :raises ValueError: If it is not a valid name.
        """
        if value is None:
            return None
        if not LABEL_VALUE.match(value):
            raise ValueError(f"{value!r} is not a pod name")
        return value

    @field_validator("contains")
    @classmethod
    def valid_contains(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        """
        Check that each text is a single line of 1 to 200 characters.

        :param value: The texts.
        :returns: The texts, unchanged.
        :raises ValueError: If a text is empty, is too long, or contains a line break.
        """
        for text in value:
            if not text:
                raise ValueError("each text must be one line of 1 to 200 characters")
            if len(text) > 200:
                raise ValueError("each text must be one line of 1 to 200 characters")
            if "\n" in text:
                raise ValueError("each text must be one line of 1 to 200 characters")
        return value

    @field_validator("pattern")
    @classmethod
    def valid_pattern(cls, value: Optional[str]) -> Optional[str]:
        """
        Check that the pattern has at most 200 characters and is a valid regular expression.

        Python's ``re`` module checks it, and accepts nearly all of the RE2 syntax. A pattern that only Loki rejects
        causes a ``LogServiceError`` when the query is sent.

        :param value: The pattern, or None.
        :returns: The pattern, unchanged.
        :raises ValueError: If the pattern is too long, or is not a valid regular expression.
        """
        if value is None:
            return None
        if len(value) > 200:
            raise ValueError("the pattern must be at most 200 characters")
        try:
            re.compile(value)
        except re.error as e:
            raise ValueError(f"the pattern is not a valid regular expression: {e}") from e
        return value

    @model_validator(mode="after")
    def valid_period(self) -> "LogQuery":
        """
        Check that the period ends after it starts, and starts within the 183 days for which lines are kept.

        The check allows five minutes more, for the time that passes between the creation of a query and its validation.

        :returns: The query, unchanged.
        :raises ValueError: If the end is not later than the start, or the start is too early.
        """
        if self.end <= self.start:
            raise ValueError("end must be later than start")
        now = datetime.now(timezone.utc)
        earliest = now - LOG_RETENTION - timedelta(minutes=5)
        if self.start < earliest:
            raise ValueError(f"start must be within the last {LOG_RETENTION.days} days")
        return self

    def logql(self) -> str:
        """
        Translate the query to LogQL, the query language of Loki.

        The components and the pod become the stream selector, in braces. Each other condition becomes a filter, ``|~``,
        which is a regular expression that the line must match. A value that must be taken literally is escaped with
        ``re2_escape()``, and everything is then escaped for a LogQL string with ``logql_string()``.

        ``start``, ``end``, ``limit`` and ``direction`` are not part of LogQL. They are sent to Loki as separate
        parameters.

        :returns: The query, e.g. ``{component=~"smarter|smarter-worker"} |~ "(?i)timeout"``.
        """
        if self.components:
            escaped_components = [re2_escape(component) for component in self.components]
            components_regex = "|".join(escaped_components)
            selector = f'component=~"{logql_string(components_regex)}"'
        else:
            selector = 'component=~".+"'
        if self.pod:
            selector += f', pod="{logql_string(self.pod)}"'
        query = "{" + selector + "}"
        for text in self.contains:
            text_regex = "(?i)" + re2_escape(text)
            query += f' |~ "{logql_string(text_regex)}"'
        if self.pattern:
            query += f' |~ "{logql_string(self.pattern)}"'
        if self.min_level:
            min_level_index = LOG_LEVEL_ORDER.index(self.min_level)
            levels = LOG_LEVEL_ORDER[min_level_index:]
            level_regexes = [LOG_LEVEL_RE2[level] for level in levels]
            levels_regex = "|".join(level_regexes)
            query += f' |~ "{logql_string(levels_regex)}"'
        return query


def re2_escape(text: str) -> str:
    """
    Escape a text so that an RE2 regular expression matches it literally.

    Python's :func:`re.escape` is not suitable, because it can escape characters that RE2 does not permit to be escaped,
    such as a space. This function escapes only the characters of :data:`RE2_SPECIAL`.

    :param text: The text.
    :returns: The text, with a backslash before each special character.
    """
    escaped_characters = []
    for character in text:
        if character in RE2_SPECIAL:
            escaped_characters.append("\\" + character)
        else:
            escaped_characters.append(character)
    escaped = "".join(escaped_characters)
    return escaped


def logql_string(value: str) -> str:
    """
    Escape a value for use between double quotes in LogQL, whose strings follow the rules of the Go language.

    :param value: The value.
    :returns: The value, with its backslashes and double quotes escaped.
    """
    # backslashes first, so that the backslashes added before double quotes are not doubled.
    escaped = value.replace("\\", "\\\\")
    escaped = escaped.replace('"', '\\"')
    return escaped


class LogService(InfrastructureService):
    """
    The searchable history of what the platform's servers logged in the last six months.

    It answers the questions that follow an incident. When did the errors begin? Which server logged them? What happened
    to this user's request yesterday? ``kubectl logs`` cannot answer them, because it reads only the pods that still
    exist.

    The callers are the MCPServer's staff-only log tools (:mod:`smarter.apps.backoffice.mcpserver.services.logs`) and
    its help desk snapshot (:mod:`smarter.apps.backoffice.mcpserver.services.helpdesk.users`). They obtain the service
    from :data:`smarter.apps.core.infrastructure.services.infrastructure` ``.logs``.

    - :meth:`query` returns the lines that match a :class:`LogQuery`.
    - :meth:`label_values` returns which components or pods logged anything in a period, so that a caller can learn what
      it may ask for.

    :class:`LokiLogService` implements the service on every platform, and :class:`InMemoryLogService` in the tests. The
    platform's logs contain operational details, so a caller must verify that the user is a member of staff. The service
    does not.
    """

    service_name = InfrastructureServiceNames.LOGS
    """The service's name in the infrastructure facade, and in its signals."""

    error_class = LogServiceError
    """The exception that the service raises when its backend fails."""

    @abstractmethod
    def query(self, query: LogQuery) -> list[LogLine]:
        """
        Return the lines that match a query.

        :param query: The query.
        :returns: At most ``query.limit`` lines. The latest is first if ``query.direction`` is ``backward``.
        :raises LogServiceError: If the log store cannot be reached, or rejects the query.
        :raises InfrastructureNotReadyError: If the platform has no log store.
        """

    @abstractmethod
    def label_values(self, label: Literal["component", "pod"], start: datetime, end: datetime) -> list[str]:
        """
        Return the values of a label in a period, e.g. the names of the pods that logged in the last hour.

        :param label: The label: ``component`` or ``pod``.
        :param start: The beginning of the period, in UTC.
        :param end: The end of the period, in UTC.
        :returns: The values, in alphabetical order.
        :raises LogServiceError: If the log store cannot be reached.
        :raises InfrastructureNotReadyError: If the platform has no log store.
        """


class LokiResultStream(BaseModel):
    """
    The lines of one container, as Loki returns them in the response to a query.

    Loki groups lines into streams. A stream contains the lines that have the same labels, so a query that matches the
    logs of three pods returns at least three streams. ``LokiLogService.query()`` merges them into one list of
    ``LogLine``.

    **Fields**

    - ``stream``: the labels, e.g. ``{"component": "smarter", "pod": "smarter-6f9c-x2", "container": "smarter"}``.
    - ``values``: the lines. Each is a list of the time, as a string of nanoseconds since 1970, and the text. A line
      that has structured metadata has a dict as a third element.
    """

    model_config = ConfigDict(extra="allow")

    stream: dict[str, str] = {}
    """The stream's labels, e.g. ``{"component": "smarter", "pod": "smarter-6f9c-x2", "container": "smarter"}``."""

    values: list[list[Union[str, dict[str, str]]]] = []
    """The stream's lines, each ``[nanoseconds, text]`` or ``[nanoseconds, text, metadata]``."""


class LokiQueryData(BaseModel):
    """
    The ``data`` of Loki's response to a query: the kind of result, and the result itself.

    It is the middle level of the response, between ``LokiResponse`` and ``LokiResultStream``.

    **Fields**

    - ``resultType``: ``streams`` for a query of log lines. The name is Loki's. Loki has other kinds of result, for
      queries that calculate a number, which Smarter never sends.
    - ``result``: one stream for each set of labels that has a matching line, or empty if no line matches.
    """

    model_config = ConfigDict(extra="allow")

    resultType: str = "streams"  # noqa: N815 (Loki's name)
    """The kind of result, which is ``streams`` for a query of log lines.

    The name is Loki's.
    """

    result: list[LokiResultStream] = []
    """The streams that have matching lines, one for each set of labels."""


class LokiResponse(BaseModel):
    """
    Loki's response to a query of log lines, as its HTTP API returns it in JSON.

    ``LokiLogService.query()`` validates each response with this model, so that something that is not a response of
    Loki, such as the error page of a proxy, causes a ``LogServiceError`` and not an obscure error later.

    **Fields**

    - ``status``: ``success``. Loki reports a failure with an HTTP status instead.
    - ``data``: the result, or None if the response has none.

    The other fields of the response, e.g. the statistics of the query, are accepted and not used.
    """

    model_config = ConfigDict(extra="allow")

    status: str = ""
    """``success``, for a query that Loki answered."""

    data: Optional[LokiQueryData] = None
    """The query's result, or None if Loki sent none."""


class LokiLabelsResponse(BaseModel):
    """
    Loki's response to a request for the values of a label, e.g. the names of all pods that logged in the last hour.

    ``LokiLogService.label_values()`` validates each response with this model.

    **Fields**

    - ``status``: ``success``. Loki reports a failure with an HTTP status instead.
    - ``data``: the values, or empty if nothing was logged in the period.
    """

    model_config = ConfigDict(extra="allow")

    status: str = ""
    """``success``, for a request that Loki answered."""

    data: list[str] = []
    """The label's values in the period, in Loki's order."""


def nanoseconds(value: datetime) -> str:
    """
    Convert a time to nanoseconds since 1970, the form in which Loki's API expects it.

    :param value: The time, with a time zone.
    :returns: The nanoseconds, as a string of digits.
    """
    seconds = value.timestamp()
    nanoseconds_since_epoch = int(seconds * 1_000_000_000)
    return str(nanoseconds_since_epoch)


def from_nanoseconds(value: str) -> datetime:
    """
    Convert a time of Loki's API, in nanoseconds since 1970, to a time in UTC.

    :param value: The nanoseconds, as a string of digits.
    :returns: The time, in UTC, to the microsecond.
    """
    seconds = int(value) / 1_000_000_000
    return datetime.fromtimestamp(seconds, tz=timezone.utc)


def _line_time(line: LogLine) -> datetime:
    """
    Return the time of a line, by which the services sort their lines.

    :param line: The line.
    :returns: The time at which the line was written.
    """
    return line.timestamp


class LokiLogService(LogService):
    """
    The platform's logs, read from the Loki server that the Helm chart installs beside the platform.

    :func:`get_logs` creates one instance for each Python process. The service is ready when
    ``smarter_settings.subsystem_logging_loki_url`` is set, e.g. to ``http://smarter-loki:3100``. The Helm chart sets
    it, and it is normally empty in local development.

    Each call sends one HTTP GET request, and waits at most :data:`REQUEST_TIMEOUT` seconds. The URL is a private
    address in the cluster, so a redirect to another address is not followed. The first request, and any request after
    which Loki's availability has changed, sends a connection signal
    (:meth:`~smarter.apps.core.infrastructure.services.base.InfrastructureService.connection_state`).

    In the unit tests the service is never ready, unless ``allow_in_tests`` is True.

    :param allow_in_tests: True to permit requests in the unit tests, normally with ``requests`` mocked.
    """

    def __init__(self, allow_in_tests: bool = False, **kwargs):
        """
        Create the service. No request is sent.

        :param allow_in_tests: True to permit requests in the unit tests, normally with ``requests`` mocked.
        :param kwargs: Passed to :class:`~smarter.apps.core.infrastructure.services.base.InfrastructureService`.
        """
        super().__init__(provider_name="loki", **kwargs)
        self.allow_in_tests = allow_in_tests

    @property
    def ready(self) -> bool:
        """
        Whether the platform has a log store, i.e. whether ``smarter_settings.subsystem_logging_loki_url`` is set.

        Loki itself is not contacted. The value is always False in the unit tests, unless ``allow_in_tests`` is True.
        """
        if running_unit_tests() and not self.allow_in_tests:
            return False
        return bool(smarter_settings.subsystem_logging_loki_url)

    def _get(self, path: str, params: dict[str, str]) -> requests.Response:
        """
        Send a GET request to Loki's API, and record whether Loki could be reached.

        :param path: The path, e.g. ``/loki/api/v1/query_range``.
        :param params: The parameters of the query string.
        :returns: The response, whose HTTP status is 200.
        :raises LogServiceError: If Loki cannot be reached, or returns another status.
        :raises InfrastructureNotReadyError: If ``smarter_settings.subsystem_logging_loki_url`` is not set.
        :raises InfrastructureConfigurationError: In the unit tests, unless ``allow_in_tests`` is True.
        """
        refuse_in_unit_tests("Loki", self.allow_in_tests)
        self.require_ready()
        url = f"{smarter_settings.subsystem_logging_loki_url}{path}"
        try:
            response = requests.get(url, params=params, timeout=REQUEST_TIMEOUT, allow_redirects=False)
        except requests.exceptions.RequestException as e:
            self.connection_state(False, type(e).__name__)
            raise LogServiceError(f"Loki could not be reached: {type(e).__name__}") from e
        self.connection_state(True)
        if response.status_code != 200:
            # Loki explains a rejected query in plain text, e.g. a bad regular expression.
            explanation = response.text[:300].strip()
            raise LogServiceError(f"Loki answered HTTP {response.status_code}: {explanation}")
        return response

    def query(self, query: LogQuery) -> list[LogLine]:
        """
        Return the lines that match a query, from Loki's ``query_range`` API.

        Loki orders the lines only within each stream. The lines of all the streams are therefore merged, and sorted by
        time again.

        :param query: The query.
        :returns: At most ``query.limit`` lines. The latest is first if ``query.direction`` is ``backward``.
        :raises LogServiceError: If Loki cannot be reached, rejects the query, or returns something that is not a
            response to a query.
        :raises InfrastructureNotReadyError: If the platform has no log store.
        """
        params = {
            "query": query.logql(),
            "start": nanoseconds(query.start),
            "end": nanoseconds(query.end),
            "limit": str(query.limit),
            "direction": query.direction,
        }
        response = self._get("/loki/api/v1/query_range", params)
        try:
            response_json = response.json()
            body = LokiResponse.model_validate(response_json)
        except ValueError as e:
            raise LogServiceError("Loki's response is not a query response") from e

        streams: list[LokiResultStream] = []
        if body.data:
            streams = body.data.result
        lines: list[LogLine] = []
        for stream in streams:
            labels = stream.stream
            for value in stream.values:
                # a value is [nanoseconds, text], or [nanoseconds, text, metadata].
                if len(value) < 2:
                    continue
                line = LogLine(
                    timestamp=from_nanoseconds(str(value[0])),
                    component=labels.get("component", ""),
                    pod=labels.get("pod", ""),
                    container=labels.get("container", ""),
                    line=str(value[1]),
                )
                lines.append(line)

        # Loki limits each query, but orders lines only within a stream.
        latest_first = query.direction == "backward"
        lines.sort(key=_line_time, reverse=latest_first)
        logger.debug("%s returned %s lines", query.logql(), len(lines))
        limited_lines = lines[: query.limit]
        return limited_lines

    def label_values(self, label: Literal["component", "pod"], start: datetime, end: datetime) -> list[str]:
        """
        Return the values of a label in a period, from Loki's ``label/<name>/values`` API.

        :param label: The label: ``component`` or ``pod``.
        :param start: The beginning of the period, in UTC.
        :param end: The end of the period, in UTC.
        :returns: The values, in alphabetical order.
        :raises LogServiceError: If Loki cannot be reached, or returns something that is not a list of label values.
        :raises InfrastructureNotReadyError: If the platform has no log store.
        """
        path = f"/loki/api/v1/label/{label}/values"
        params = {"start": nanoseconds(start), "end": nanoseconds(end)}
        response = self._get(path, params)
        try:
            response_json = response.json()
            body = LokiLabelsResponse.model_validate(response_json)
        except ValueError as e:
            raise LogServiceError("Loki's response is not a label values response") from e
        values = sorted(body.data)
        return values


class InMemoryLogService(LogService):
    """
    A substitute for Loki that searches a list of lines in memory, for tests and local development.

    A test installs it with :func:`configure_logs`, defines what the servers logged, and runs the code that reads the
    logs:

    .. code-block:: python

        logs = InMemoryLogService()
        logs.lines.append(LogLine(timestamp=now, component="smarter-worker", line="ERROR could not send the email"))
        configure_logs(lambda: logs)
        infrastructure.logs.query(LogQuery.last(timedelta(hours=1), contains=("email",)))  # the line
        logs.queries  # every query, to verify what the code asked for
        configure_logs(None)

    It is stricter than Loki in one respect. Loki filters by level with an expression that can match anywhere in a line,
    so it can return a line whose own level is too low. This service compares the real level of each line.

    A ``pattern`` is evaluated with Python's :mod:`re` instead of RE2.

    :param ready: Whether the service is ready. Pass False to test a platform without a log store.
    """

    def __init__(self, ready: bool = True, **kwargs):
        """
        Create the service, without any lines.

        :param ready: Whether the service is ready. If False, every call raises
            :class:`~smarter.apps.core.infrastructure.exceptions.InfrastructureNotReadyError`.
        :param kwargs: Passed to :class:`~smarter.apps.core.infrastructure.services.base.InfrastructureService`.
        """
        super().__init__(provider_name="memory", **kwargs)
        self._ready = ready
        self.lines: list[LogLine] = []
        """The log, in any order: tests add lines here."""
        self.queries: list[LogQuery] = []
        """Every query, in order, for tests to inspect."""

    @property
    def ready(self) -> bool:
        """Whether the service is ready, as the constructor set it."""
        return self._ready

    def matches(self, query: LogQuery, line: LogLine) -> bool:
        """
        Return whether a line satisfies every condition of a query.

        :param query: The query. Its ``limit`` and ``direction`` are ignored.
        :param line: The line.
        :returns: True if the line is in the period, and matches the components, the pod, the texts, the minimum level
            and the pattern.
        """
        if line.timestamp < query.start:
            return False
        if line.timestamp > query.end:
            return False
        if query.components and line.component not in query.components:
            return False
        if query.pod and line.pod != query.pod:
            return False
        lower_line = line.line.lower()
        for text in query.contains:
            if text.lower() not in lower_line:
                return False
        if query.min_level and not at_least(line.level, query.min_level):
            return False
        if query.pattern and not re.search(query.pattern, line.line):
            return False
        return True

    def query(self, query: LogQuery) -> list[LogLine]:
        """
        Return the lines of :attr:`lines` that match a query, and record the query in :attr:`queries`.

        :param query: The query.
        :returns: At most ``query.limit`` lines. The latest is first if ``query.direction`` is ``backward``.
        :raises InfrastructureNotReadyError: If the service is not ready.
        """
        self.require_ready()
        self.queries.append(query)
        matching_lines = [line for line in self.lines if self.matches(query, line)]
        latest_first = query.direction == "backward"
        matching_lines.sort(key=_line_time, reverse=latest_first)
        limited_lines = matching_lines[: query.limit]
        return limited_lines

    def label_values(self, label: Literal["component", "pod"], start: datetime, end: datetime) -> list[str]:
        """
        Return the values of a label among the lines of :attr:`lines` that are in a period.

        :param label: The label: ``component`` or ``pod``.
        :param start: The beginning of the period, in UTC.
        :param end: The end of the period, in UTC.
        :returns: The values, without duplicates, in alphabetical order.
        :raises InfrastructureNotReadyError: If the service is not ready.
        """
        self.require_ready()
        values = set()
        for line in self.lines:
            if start <= line.timestamp <= end:
                values.add(getattr(line, label))
        sorted_values = sorted(values)
        return sorted_values


_logs_factory: Optional[Callable[[], LogService]] = None
"""The factory that :func:`configure_logs` set, or None for :class:`LokiLogService`."""

_logs: Optional[LogService] = None
"""The log service that :func:`get_logs` created, or None until it is first called."""


def configure_logs(factory: Optional[Callable[[], LogService]]) -> None:
    """
    Set the function that creates the log service, normally so that a test can replace Loki.

    The current service is discarded, and the next call of :func:`get_logs` creates another.

    :param factory: A function that returns the service, or None to restore the default, :class:`LokiLogService`.
    """
    global _logs_factory, _logs  # pylint: disable=global-statement
    _logs_factory = factory
    _logs = None


def get_logs() -> LogService:
    """
    Return the log service of this process, and create it if necessary.

    :returns: The service that the function given to :func:`configure_logs` created, or a :class:`LokiLogService` by
        default.
    """
    global _logs  # pylint: disable=global-statement
    if _logs is None:
        if _logs_factory is not None:
            _logs = _logs_factory()
        else:
            _logs = LokiLogService()
    return _logs


__all__ = [
    "LOG_LEVEL_ORDER",
    "LOG_RETENTION",
    "MAX_QUERY_LINES",
    "InMemoryLogService",
    "LogLevel",
    "LogLine",
    "LogQuery",
    "LogService",
    "LokiLogService",
    "at_least",
    "configure_logs",
    "get_logs",
    "logql_string",
    "parse_level",
    "re2_escape",
]
