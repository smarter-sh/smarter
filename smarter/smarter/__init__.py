"""
Smarter, a platform for building AI applications without code, and for teaching AI.

This is the Django project's package. It contains:

- :mod:`smarter.apps`: the Django apps, in the groups ``core``, ``backoffice`` and ``frontoffice``.
- :mod:`smarter.lib`: the framework that the apps are built on, which imports none of them.
- :mod:`smarter.common`: the settings, constants, exceptions and helpers that everything else uses.
- :mod:`smarter.settings`: the Django settings of each environment.
- :mod:`smarter.hosts` and :mod:`smarter.urls`: the hosts that the platform answers, and the urls of each.
- :mod:`smarter.asgi` and :mod:`smarter.workers`: the entry points of the web server and the Celery workers.

Importing the package installs PyMySQL in place of the ``MySQLdb`` driver that Django's MySQL backend expects. PyMySQL
is pure Python, so the platform needs no compiled MySQL client library.
"""

import pymysql

from .__version__ import __version__ as _version

pymysql.install_as_MySQLdb()


__title__ = "smarter"
"""The name of the package."""

__description__ = "A declarative platform for managing AI resources."
"""A description in one sentence."""

__version__ = _version
"""The version of the platform.

See :mod:`smarter.__version__`.
"""

__author__ = "Lawrence P. McDaniel - https://lawrencemcdaniel.com"
"""The author, with their website."""

__author_email__ = "lpm0073@gmail.com"
"""The address of the author."""

__license__ = "GNU Affero General Public License v3.0 or later (AGPL-3.0-or-later)"
"""The license, with its SPDX identifier."""

__copyright__ = "Copyright (c) 2023 Lawrence P. McDaniel"
"""The copyright notice."""

__url__ = "https://smarter.sh"
"""The website of the project."""

__all__ = [
    "__title__",
    "__description__",
    "__version__",
    "__author__",
    "__author_email__",
    "__license__",
    "__copyright__",
    "__url__",
]
