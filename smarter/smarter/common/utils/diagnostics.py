"""
Collect technical information about the running process, for troubleshooting.

When a deployment misbehaves, the first questions are which versions it runs, how long it has been up, and whether it is
short of memory. :func:`get_diagnostics` answers them from within the process, without access to its container.
:meth:`smarter_settings.to_json() <smarter.common.conf.settings.Settings.to_json>` includes the result with the
platform's settings.
"""

import os
import platform  # library to view information about the server host this module runs on
import sys
import threading
import time
from importlib.metadata import distributions  # library for accessing package metadata

import psutil

from smarter.lib.typing import SmarterDictType


def get_diagnostics() -> SmarterDictType:
    """
    Return a snapshot of the process, its host and its Python installation.

    The result has the following structure:

    - ``created_at``: the time of the snapshot.
    - ``environment``:

      - ``platform``: the operating system, and the id, working directory, start time and uptime of the process.
      - ``python``: the version of Python, the installed packages with their versions, and the names of the loaded
        modules.
      - ``resources``: the memory and CPU usage, open files and threads of the process, and the usage of the disk.
      - ``network``: the network connections of the process.

    .. note::

        The function takes at least 0.1 seconds, because it measures the CPU usage over that interval, and it lists all
        installed packages. Don't call it in every request.

    :returns: The snapshot, as a nested dictionary that can be serialized as JSON.
    """

    def get_installed_packages():
        """
        Return the installed Python packages.

        :returns: The name and version of each.
        """
        return [(dist.metadata["Name"], dist.version) for dist in distributions()]

    packages = get_installed_packages()
    packages_dict = [{"name": name, "version": version} for name, version in packages]

    retval = {
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
        "environment": {
            "platform": {
                "os": {
                    "name": os.name,
                    "cwd": os.getcwd(),
                    "process_id": os.getpid(),
                    "parent_process_id": os.getppid(),
                    "start_time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(psutil.Process().create_time())),
                    "uptime_seconds": int(time.time() - psutil.Process().create_time()),
                },
                "system": platform.system(),
                "release": platform.release(),
            },
            "python": {
                "python_version": platform.python_version(),
                "python_implementation": platform.python_implementation(),
                "python_compiler": platform.python_compiler(),
                "python_build": platform.python_build(),
                "python_installed_packages": packages_dict,
                "loaded_modules": list(sys.modules.keys()),
            },
            "resources": {
                "memory_info": psutil.Process().memory_info()._asdict(),
                "cpu_percent": psutil.Process().cpu_percent(interval=0.1),
                "open_files": [f.path for f in psutil.Process().open_files()],
                "num_threads": psutil.Process().num_threads(),
                "thread_info": [
                    {
                        "id": t.ident,
                        "name": t.name,
                        "is_alive": t.is_alive(),
                    }
                    for t in threading.enumerate()
                ],
                "disk_usage": psutil.disk_usage(os.getcwd())._asdict(),
            },
            "network": {
                "connections": [
                    {
                        "fd": c.fd,
                        "family": str(c.family),
                        "type": str(c.type),
                        "laddr": c.laddr,
                        "raddr": c.raddr,
                        "status": c.status,
                    }
                    for c in psutil.Process().net_connections()
                ],
            },
        },
    }
    return retval


__all__ = ["get_diagnostics"]
