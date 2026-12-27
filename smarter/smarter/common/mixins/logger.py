"""
The logger of :mod:`smarter.common.mixins.middleware_mixin`.

The Waffle switch ``MIDDLEWARE_LOGGING`` turns its messages on and off, so that an administrator can see how the
middleware treats requests without restarting the platform.

A switch is a database record, and requires that Django's apps are loaded. If they aren't when this module is imported,
e.g. while Sphinx builds the documentation or ``collectstatic`` runs, the logger has no switch.
"""

from django.apps import apps
from django.core.exceptions import AppRegistryNotReady

from smarter.lib import logging

# guard against Sphinx doc build circular import errors
logger = logging.getSmarterLogger(__name__)
if apps.ready:
    try:
        # this resolves an import issue in collect static assets where Django apps are not yet importable
        # pylint: disable=import-outside-toplevel,C0412
        from smarter.lib.django.waffle import SmarterWaffleSwitches

        logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.MIDDLEWARE_LOGGING])
    # pylint: disable=broad-except
    except (AppRegistryNotReady, ImportError):
        pass
