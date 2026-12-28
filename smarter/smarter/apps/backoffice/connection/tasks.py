# pylint: disable=unused-argument
"""
The Celery tasks of the Connection app, of which there are none.

A connection is created and tested during the request that applies its manifest. The queries that plugins send through a
connection run in the tool worker, with the tasks of :mod:`smarter.apps.backoffice.llmtool.tasks`.
"""

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

# from smarter.workers.celery import app


logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.CONNECTION_LOGGING]
)
