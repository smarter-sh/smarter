"""
The tool worker's Celery task, which runs a tool call, and the lines it logs (ADR-038).

:func:`run_tool_call` is the only task that the tool worker and the Extension worker register
(:data:`smarter.lib.celery_conf.TOOL_WORKER_TASKS`). It is sent by
:func:`smarter.apps.llmtool.tasks.queue.queue_run_tool_call`, never with ``.apply_async()`` anywhere else (ADR-030,
rule 10).
"""

import time
from typing import TYPE_CHECKING, Optional

from smarter.apps.llmtool.const import TASK_NAME_PREFIX
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.workers.celery import app

if TYPE_CHECKING:
    from smarter.apps.llmtool.runner import ToolCallLabel, ToolCallResult

tool_worker_logger = logging.getSmarterLogger(__name__)
"""The tool worker's logger, which no switch silences: the tool worker has no database to read one from."""


def describe_tool_call_outcome(result: "ToolCallResult") -> str:
    """
    Describe a tool call's outcome for the tool worker's log, without its value or its failure's text.

    A failure's text can hold what the tool or its server answered, e.g. a database driver's message
    with a user name, so only the kind of outcome and the HTTP status are logged.

    :param result: The call's result.
    :returns: ``succeeded``, ``tool error`` or ``failed``, with `` (HTTP <status>)`` when there was a
        response.
    """
    if result.failure is not None:
        outcome = "failed"
    elif result.is_error:
        outcome = "tool error"
    else:
        outcome = "succeeded"
    if result.status_code is not None:
        outcome = f"{outcome} (HTTP {result.status_code})"
    return outcome


def read_tool_call_label(label_json: Optional[str]) -> Optional["ToolCallLabel"]:
    """
    Read the label that the app sent with a tool call.

    :param label_json: The :class:`~smarter.apps.llmtool.runner.models.ToolCallLabel`, as JSON, or None.
    :returns: The label, or None when there is none or it can't be read.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.llmtool.runner import ToolCallLabel

    if not label_json:
        return None
    try:
        label = ToolCallLabel.model_validate_json(label_json)
    # a label that can't be read never stops the call.
    # pylint: disable=broad-exception-caught
    except Exception:
        return None
    return label


def describe_tool_call_label(label_json: Optional[str]) -> str:
    """
    Describe the label that the app sent with a tool call, for the tool worker's log.

    :param label_json: The :class:`~smarter.apps.llmtool.runner.models.ToolCallLabel`, as JSON, or None.
    :returns: The label's description, ``unlabeled``, or ``unreadable label``.
    """
    if not label_json:
        return "unlabeled"
    label = read_tool_call_label(label_json)
    if label is None:
        return "unreadable label"
    description = label.describe()
    return description


@app.task(
    name=f"{TASK_NAME_PREFIX}.run_tool_call",
    queue=smarter_settings.app_tools_tasks_celery_task_queue,
    ignore_result=False,
    acks_late=False,
)
def run_tool_call(kind: str, call_token: str, label_json: Optional[str] = None) -> str:
    """
    Run one resolved LLM tool call, in the tool worker, ``smarter-worker-tools``, and return its result.

    :class:`~smarter.apps.llmtool.runner.runner.RemoteToolRunner` sends it, and waits for its result
    (ADR-038). The call arrives encrypted with its queue's keys, is decrypted and rebuilt from its JSON with its
    kind's model, run in this process by its kind's executor, and its
    :class:`~smarter.apps.llmtool.runner.models.ToolCallResult` returned as JSON, encrypted the same way, so that
    Redis holds neither in the clear (:mod:`smarter.apps.llmtool.runner.encryption`, issue #1293).

    It never retries: a tool call can change something, and must not run twice. It never raises, and logs
    neither the call, which holds credentials, nor its result; nor does Celery, in the tool worker
    (:func:`smarter.lib.celery_conf.hide_tool_calls_from_logs`). It logs one line per call: its kind, its
    label (the tool, the LLMClient, the masked chat session and the request), its outcome and how long it
    took.

    :param kind: The call's ``kind``, e.g. ``mcp``.
    :param call_token: The resolved call, as JSON, encrypted with its queue's keys.
    :param label_json: The call's :class:`~smarter.apps.llmtool.runner.models.ToolCallLabel`, as JSON, or
        None for a call that the app didn't label.
    :returns: The result, as JSON, encrypted with the queue's keys, or an empty string if it can't be encrypted,
        which the app reports as a result it couldn't read.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.llmtool.runner import (
        InProcessToolRunner,
        ToolCallResult,
        call_model_for,
        kind_runs_in_this_worker,
        running_in_tool_worker,
    )
    from smarter.apps.llmtool.runner.encryption import (
        SmarterToolCallEncryptionError,
        decrypt_for_queue,
    )

    started = time.monotonic()
    # each worker without a database runs its own queue's kind of call: the tool worker every kind but an
    # Extension's, the Extension worker only Extensions' (issue #1077). Another kind on its queue wasn't sent
    # by the app.
    if smarter_settings.database_unavailable and not kind_runs_in_this_worker(kind):
        result = ToolCallResult(failure=f"this worker doesn't run {kind} calls")
        log_tool_call(kind, label_json, result, started)
        return encrypted_result(kind, result)
    queue = arrival_queue(kind)
    try:
        call_json = decrypt_for_queue(queue, call_token)
    except SmarterToolCallEncryptionError as e:
        result = ToolCallResult(failure=f"the tool worker could not decrypt the {kind} call: {e}")
        log_tool_call(kind, label_json, result, started)
        return encrypted_result(kind, result)
    try:
        model = call_model_for(kind)
        call = model.model_validate_json(call_json)
    # a call that can't be rebuilt is reported to the LLM, rather than raised to Celery.
    # pylint: disable=broad-exception-caught
    except Exception as e:
        result = ToolCallResult(failure=f"the tool worker could not read the {kind} call: {type(e).__name__}")
        log_tool_call(kind, label_json, result, started)
        return encrypted_result(kind, result)
    try:
        with running_in_tool_worker():
            result = InProcessToolRunner().run(call)
    # an executor reports its failures in its result; one that raises is reported the same way, by its
    # type only: Celery would log the exception with the task's arguments, and its message can hold a
    # url with a credential.
    # pylint: disable=broad-exception-caught
    except Exception as e:
        result = ToolCallResult(failure=f"the tool worker could not run the {kind} call: {type(e).__name__}")
    log_tool_call(kind, label_json, result, started)
    return encrypted_result(kind, result)


def arrival_queue(kind: str) -> str:
    """
    Return the queue that a tool call arrived on, whose keys encrypt it and its result.

    In a worker without a database, its own queue: a call of the other worker's kind, which it refuses, is
    answered with the keys that it holds. Elsewhere, e.g. a task that runs eagerly in a test, the kind's queue,
    which the app sent it to.

    :param kind: The call's ``kind``.
    :returns: The queue's name.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.llmtool.runner import queue_for_kind

    if smarter_settings.database_unavailable:
        return smarter_settings.tool_worker_queue
    queue = queue_for_kind(kind)
    return queue


def encrypted_result(kind: str, result: "ToolCallResult") -> str:
    """
    Return a tool call's result as JSON, encrypted with the keys of the queue it arrived on, as the app reads it.

    :param kind: The call's ``kind``.
    :param result: The result.
    :returns: The encrypted result, or an empty string if this worker has no key to encrypt it with, which the
        app reports as a result that it couldn't read. Never the result in the clear: it can hold what the tool
        returned, e.g. a customer's data.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.llmtool.runner.encryption import (
        SmarterToolCallEncryptionError,
        encrypt_for_queue,
    )

    queue = arrival_queue(kind)
    try:
        token = encrypt_for_queue(queue, result.model_dump_json())
    except SmarterToolCallEncryptionError as e:
        tool_worker_logger.error("the result of a %s call could not be encrypted: %s", kind, e)
        return ""
    return token


def log_tool_call(kind: str, label_json: Optional[str], result: "ToolCallResult", started: float) -> None:
    """
    Log one line for a tool call that the tool worker ran: what it was for, and how it ended.

    It logs at INFO, through :data:`tool_worker_logger`, which no waffle switch silences: the tool worker
    has no database to read a switch from. A call that couldn't be made, or that the tool answered with an
    error, is a WARNING, unless its label says that the app already records its target as failing
    (:attr:`~smarter.apps.llmtool.runner.models.ToolCallLabel.known_failing`).

    :param kind: The call's ``kind``.
    :param label_json: The call's label, as JSON, or None.
    :param result: The call's result.
    :param started: When the task started, from :func:`time.monotonic`.
    """
    elapsed = time.monotonic() - started
    task_id = run_tool_call.request.id or "-"
    description = describe_tool_call_label(label_json)
    outcome = describe_tool_call_outcome(result)
    label = read_tool_call_label(label_json)
    level = logging.INFO
    if result.failure is not None or result.is_error:
        level = logging.WARNING
        # the app warned when the target began failing, and records it in the target's status.
        if label is not None and label.known_failing:
            level = logging.INFO
    tool_worker_logger.log(
        level,
        "%s call %s %s in %.3fs: %s",
        kind,
        task_id,
        outcome,
        elapsed,
        description,
    )


__all__ = [
    "describe_tool_call_label",
    "describe_tool_call_outcome",
    "log_tool_call",
    "read_tool_call_label",
    "run_tool_call",
    "tool_worker_logger",
]
