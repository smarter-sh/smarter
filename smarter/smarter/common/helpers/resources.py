"""
Comparison of a container's CPU and memory limits with the requirements of its server.

Each Uvicorn worker is a separate process that imports Django and shares no memory with the others, so the requirements
grow with the number of workers. A worker uses about 420 MB when idle, and at most one core. The processes of a Celery
worker are forked after Django is loaded and share most of its memory, so a Celery container counts as one process.

This module uses only the standard library, so that it can run while Django's settings are loaded.
"""

import math
import multiprocessing
import os
from typing import TYPE_CHECKING, Optional

from .processes import is_first_worker

if TYPE_CHECKING:
    from smarter.lib.logging.waffle_switched_logger import WaffleSwitchedLoggerWrapper

MEMORY_GIB_PER_WORKER = 0.5
"""
The memory in GiB to recommend for each Uvicorn worker.

A worker uses about 420 MB when idle. The rest is for the threads and buffers of the requests that it processes.
"""

MEMORY_HEADROOM_GIB = 0.5
"""
The memory in GiB to recommend in addition to that of the workers.

It is for the server's parent process and for short peaks.
"""

CGROUP_CPU_MAX = "/sys/fs/cgroup/cpu.max"
"""The file in which Linux provides the CPU quota and period of a container, e.g. ``200000 100000`` for two cores."""

CGROUP_MEMORY_MAX = "/sys/fs/cgroup/memory.max"
"""The file in which Linux provides the memory limit of a container in bytes, or ``max`` if there is no limit."""

PROC_MEMINFO = "/proc/meminfo"
"""The file in which Linux provides the total memory of the host."""


def cpu_limit() -> int:
    """
    Return the number of cores that the container may use, rounded up.

    The value is the cgroup v2 quota, or the number of cores available to the process if there is no quota.

    :returns: The number of cores.
    """
    if os.path.exists(CGROUP_CPU_MAX):
        with open(CGROUP_CPU_MAX, encoding="utf-8") as f:
            quota, period = f.read().strip().split()
        if quota != "max":
            return math.ceil(int(quota) / int(period))
    # os.process_cpu_count() (Python 3.13+) counts the cores this process may run on.
    available_cores = getattr(os, "process_cpu_count", os.cpu_count)
    return available_cores() or 1


def memory_limit_gib() -> float:
    """
    Return the memory that the container may use.

    The value is the cgroup v2 limit, or the host's total memory if there is no limit.

    :returns: The memory in GiB.
    :raises ValueError: If the host's total memory can't be read.
    """
    if os.path.exists(CGROUP_MEMORY_MAX):
        with open(CGROUP_MEMORY_MAX, encoding="utf-8") as f:
            memory_max = f.read().strip()
        if memory_max != "max":
            return int(memory_max) / 1024**3
    with open(PROC_MEMINFO, encoding="utf-8") as f:
        for line in f:
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) / 1024**2
    raise ValueError(f"MemTotal not found in {PROC_MEMINFO}")


def workers_from_command_line(args: list[str]) -> Optional[int]:
    """
    Return the value of Uvicorn's ``--workers`` option.

    :param args: The arguments of the command line.
    :returns: The number of workers, or None if the option is absent.
    """
    for i, arg in enumerate(args):
        if arg.startswith("--workers="):
            return int(arg.split("=", 1)[1])
        if arg == "--workers" and i + 1 < len(args):
            return int(args[i + 1])
    return None


def uvicorn_workers() -> int:
    """
    Return the number of Uvicorn workers in the container.

    The value comes from the ``--workers`` option of the parent process, or else from ``WEB_CONCURRENCY``. A process
    that isn't a worker of a multi-process Uvicorn server counts as one.

    :returns: The number of workers, which is at least 1.
    """
    if multiprocessing.parent_process() is None:
        return 1
    try:
        with open(f"/proc/{os.getppid()}/cmdline", encoding="utf-8") as f:
            args = [arg for arg in f.read().split("\0") if arg]
        workers = workers_from_command_line(args)
    except (OSError, ValueError):
        workers = None
    if workers is None:
        try:
            workers = int(os.environ.get("WEB_CONCURRENCY", "1"))
        except ValueError:
            workers = 1
    return max(workers, 1)


def recommended_cpu(workers: int) -> int:
    """
    Return the recommended CPU limit: one core per worker.

    :param workers: The number of Uvicorn workers.
    :returns: The number of cores.
    """
    return max(workers, 1)


def recommended_memory_gib(workers: int) -> float:
    """
    Return the recommended memory limit.

    :param workers: The number of Uvicorn workers.
    :returns: The memory in GiB: :data:`MEMORY_GIB_PER_WORKER` for each worker, plus :data:`MEMORY_HEADROOM_GIB`.
    """
    return max(workers, 1) * MEMORY_GIB_PER_WORKER + MEMORY_HEADROOM_GIB


def log_resource_limits(logger: "WaffleSwitchedLoggerWrapper") -> None:
    """
    Log the container's CPU and memory limits, and warn if they are below the recommended values.

    Every process logs the limits at DEBUG. Only one worker of a server logs the warnings. See
    :func:`~smarter.common.helpers.processes.is_first_worker`.

    :param logger: The logger.
    """
    try:
        cpu = cpu_limit()
        memory = memory_limit_gib()
    except OSError as e:
        logger.warning("resource limits not available: %s", e)
        return
    except (ValueError, IndexError) as e:
        logger.error("error parsing resource limits: %s", e)
        return

    workers = uvicorn_workers()
    min_cpu = recommended_cpu(workers)
    min_memory = recommended_memory_gib(workers)
    logger.debug(
        "CPU limit: %s cores, memory limit: %.2f GiB, uvicorn workers: %s",
        cpu,
        memory,
        workers,
    )
    if (cpu >= min_cpu and memory >= min_memory) or not is_first_worker("resource-limits"):
        return
    if cpu < min_cpu:
        logger.warning(
            "recommended minimum CPU limit for %s uvicorn worker(s) is %s. Detected: %s cores",
            workers,
            min_cpu,
            cpu,
        )
    if memory < min_memory:
        logger.warning(
            "recommended minimum memory limit for %s uvicorn worker(s) is %.2f GiB. " "Detected: %.2f GiB",
            workers,
            min_memory,
            memory,
        )


__all__ = [
    "MEMORY_GIB_PER_WORKER",
    "MEMORY_HEADROOM_GIB",
    "cpu_limit",
    "log_resource_limits",
    "memory_limit_gib",
    "recommended_cpu",
    "recommended_memory_gib",
    "uvicorn_workers",
    "workers_from_command_line",
]
