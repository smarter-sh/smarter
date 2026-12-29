"""
The Celery app, as the workers load it.

.. code-block:: console

    celery -A smarter.workers.celery.app worker --loglevel=info -Q default_celery_task_queue

The app itself is :data:`smarter.lib.celery_conf.APP`, which reads the Django settings and finds the tasks of the
installed apps. A worker is started by the ``celery`` command, not by ``manage.py``, so nothing has selected its
settings yet. This module does so before it imports the app. It uses the environment that ``SMARTER_ENVIRONMENT`` names,
unless ``DJANGO_SETTINGS_MODULE`` is set.

Celery Beat loads :mod:`smarter.workers.celerybeat` instead, which adds the schedule.
"""

import os

from smarter.common.conf import smarter_settings

# Set the default Django settings module for the 'celery' program, and then instantiate the Celery
# singleton: importing the Celery app reads the Django settings, so the import must follow. The default is
# the module of the environment that smarter_settings name (SMARTER_ENVIRONMENT), as manage.py, asgi.py and
# wsgi.py choose it, so that a worker needs no DJANGO_SETTINGS_MODULE of its own. One that is set still wins.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "smarter.settings." + smarter_settings.environment)

# pylint: disable=wrong-import-position,unused-import
from smarter.lib.celery_conf import APP as app  # noqa: E402

__all__ = ("app",)
