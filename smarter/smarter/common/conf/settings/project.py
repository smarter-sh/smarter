# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""Information about the running software: versions, the source code repository and paths."""

import os
from functools import cached_property
from typing import List

from pydantic import BaseModel

from smarter.common.conf.const import DOT_ENV_LOADED
from smarter.common.utils import get_repository_url, get_semantic_version


class ProjectSettings(BaseModel):
    """Information about the running software: versions, the source code repository and paths."""

    @property
    def data_directory(self) -> str:
        """The data directory in the container, ``/home/smarter_user/data``, which the Dockerfile creates."""
        return "/home/smarter_user/data"

    @property
    def is_using_dotenv_file(self) -> bool:
        """Whether a ``.env`` file was loaded.

        This is usually the case only in a local development environment.
        """
        return DOT_ENV_LOADED

    @cached_property
    def environment_variables(self) -> List[str]:
        """The names of all environment variables of the process, without their values."""
        return list(os.environ.keys())

    @cached_property
    def version(self) -> str:
        """
        The version of the platform, e.g. ``0.13.35``.

        It is read from ``smarter/__version__.py``, which semantic-release updates on each release. Do not edit that
        file.
        """
        return get_semantic_version()

    @cached_property
    def repository_url(self) -> str:
        """
        The https url of the source code repository, e.g. ``https://github.com/smarter-sh/smarter``.

        It is that of the git remote ``origin``, so that a fork links to its own repository. In the Docker image, which
        has no ``.git`` directory, it is :data:`~smarter.common.utils.repository.DEFAULT_REPOSITORY_URL`. See
        :func:`smarter.common.utils.repository.get_repository_url`.
        """
        return get_repository_url()

    @cached_property
    def python_version(self) -> str:
        """The version of Python, e.g. ``3.14.10``."""
        try:
            # pylint: disable=import-outside-toplevel
            import platform as sys_platform

            return sys_platform.python_version()
        # pylint: disable=broad-except
        except Exception:  # catch broad exceptions to avoid any issues with retrieving Python version
            return "Unknown Python version"

    @cached_property
    def pydantic_version(self) -> str:
        """The version of Pydantic, e.g. ``2.14.3``."""
        try:
            # pylint: disable=import-outside-toplevel
            import pydantic

            return pydantic.__version__
        # pylint: disable=broad-except
        except Exception:  # catch broad exceptions to avoid any issues with retrieving Pydantic version
            return "Unknown Pydantic version"

    @cached_property
    def drf_version(self) -> str:
        """The version of Django REST Framework, e.g. ``3.16.1``."""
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
        The operating system and its version: the first two components of :func:`platform.platform`, e.g.

        ``Linux 6.12.0``.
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
        """The version of Django, e.g. ``6.0.10``."""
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
        """The cache directory in the container, ``/home/smarter_user/.cache``, which the Dockerfile creates."""
        return "/home/smarter_user/.cache"


__all__ = ["ProjectSettings"]
