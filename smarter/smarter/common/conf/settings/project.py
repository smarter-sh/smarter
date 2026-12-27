# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""
Report the versions, the source code repository and the directories of the running software.

Unlike the other groups of settings, nothing here can be configured. The values are determined from the installed
software, so that the web console, the api and support staff can state exactly what is running. This is needed, for
example, to reproduce a bug, or to verify that a deployment was successful.

A version that can't be determined is reported as text such as ``Unknown Django version``, because this information must
never prevent the platform from starting.
"""

import os
from functools import cached_property
from typing import List

from pydantic import BaseModel

from smarter.common.conf.const import DOT_ENV_LOADED
from smarter.common.utils import get_repository_url, get_semantic_version


class ProjectSettings(BaseModel):
    """
    Provide the versions, the source code repository and the directories of the running software.

    The values are read-only properties of ``smarter_settings``:

    .. code-block:: python

        from smarter.common.conf import smarter_settings

        smarter_settings.version         # e.g. "1.4.0"
        smarter_settings.django_version  # e.g. "6.0.11"

    Each value is determined when it is first used, and then cached.
    """

    @property
    def data_directory(self) -> str:
        """
        The directory in the container for files that the platform writes, ``/home/smarter_user/data``.

        The Dockerfile creates it. It isn't persistent: its content is lost when the container is replaced.

        :type: str
        """
        return "/home/smarter_user/data"

    @property
    def is_using_dotenv_file(self) -> bool:
        """
        Whether a ``.env`` file was loaded, as is usual in local development.

        In a deployed environment, it is False, because the Helm chart sets the environment variables of the container.

        :type: bool
        """
        return DOT_ENV_LOADED

    @cached_property
    def environment_variables(self) -> List[str]:
        """
        The names of all environment variables of the process, for debugging.

        The values aren't included, because some of them are credentials.

        :type: List[str]
        """
        return list(os.environ.keys())

    @cached_property
    def version(self) -> str:
        """
        The version of the platform, e.g. ``1.4.0``.

        semantic-release determines the version from the commits, and writes it to ``smarter/__version__.py`` on each
        release. Don't edit that file. See :func:`~smarter.common.utils.version.get_semantic_version`.

        :type: str
        """
        return get_semantic_version()

    @cached_property
    def repository_url(self) -> str:
        """
        The https url of the source code repository, e.g. ``https://github.com/smarter-sh/smarter``.

        The web console links to it. It is that of the git remote ``origin``, so a fork links to its own repository. The
        Docker image has no ``.git`` directory, and uses
        :data:`~smarter.common.utils.repository.DEFAULT_REPOSITORY_URL`. See
        :func:`~smarter.common.utils.repository.get_repository_url`.

        :type: str
        """
        return get_repository_url()

    @cached_property
    def python_version(self) -> str:
        """
        The version of the Python interpreter, e.g. ``3.14.11``.

        :type: str
        """
        try:
            # pylint: disable=import-outside-toplevel
            import platform as sys_platform

            return sys_platform.python_version()
        # pylint: disable=broad-except
        except Exception:  # catch broad exceptions to avoid any issues with retrieving Python version
            return "Unknown Python version"

    @cached_property
    def pydantic_version(self) -> str:
        """
        The version of Pydantic, which validates the settings and the manifests, e.g. ``2.14.3``.

        :type: str
        """
        try:
            # pylint: disable=import-outside-toplevel
            import pydantic

            return pydantic.__version__
        # pylint: disable=broad-except
        except Exception:  # catch broad exceptions to avoid any issues with retrieving Pydantic version
            return "Unknown Pydantic version"

    @cached_property
    def drf_version(self) -> str:
        """
        The version of Django REST Framework, with which the api is implemented, e.g. ``3.16.1``.

        :type: str
        """
        try:
            # pylint: disable=import-outside-toplevel
            import rest_framework

            return rest_framework.VERSION
        # pylint: disable=broad-except
        except Exception:  # catch broad exceptions to avoid any issues with retrieving DRF version
            return "Unknown DRF version"

    @cached_property
    def linux_distribution(self) -> str:
        """
        The name and version of the operating system, e.g. ``Linux 6.12.0``.

        It consists of the first two components of :func:`platform.platform`. Despite the name of the property, it is
        the version of the kernel, not that of a distribution. On a computer with macOS, it begins with ``macOS``.

        :type: str
        """
        try:
            # pylint: disable=import-outside-toplevel
            import platform

            if hasattr(platform, "platform"):
                return " ".join(
                    platform.platform().split("-")[:2]
                )  # Get the first two components of the platform string
            else:
                return "Unknown Linux distribution"
        # pylint: disable=broad-except
        except Exception:
            return "Unknown Linux distribution"

    @cached_property
    def django_version(self) -> str:
        """
        The version of Django, e.g. ``6.0.11``.

        :type: str
        """
        try:
            # pylint: disable=import-outside-toplevel
            import django

            return django.get_version()
        # pylint: disable=broad-except
        except ImportError:
            return "Django not installed"
        except Exception:  # catch broad exceptions to avoid any issues with retrieving Django version
            return "Unknown Django version"

    @property
    def cache_path(self) -> str:
        """
        The directory in the container for cached files, ``/home/smarter_user/.cache``.

        The Dockerfile creates it. It is unrelated to Redis, in which the platform caches its data.

        :type: str
        """
        return "/home/smarter_user/.cache"


__all__ = ["ProjectSettings"]
