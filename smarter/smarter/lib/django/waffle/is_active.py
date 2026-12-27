"""
Read the state of waffle switches, quickly and without ever raising an exception.

A waffle switch enables or disables a feature of the running platform without a deployment. :func:`switch_is_active` is
called many times in each request, by loggers and middleware, so an error or a delay in it would affect the entire
platform. It therefore differs from the function of the same name in django-waffle:

- The state is cached in the process for :data:`SWITCH_CACHE_SECONDS`, in addition to waffle's cache in Redis.
- If Redis is unavailable, the switch is read from the database.
- If the database is unavailable as well, or isn't initialized yet, the switch is considered inactive.
- A switch that doesn't exist in the database is created with its default state from
  :mod:`smarter.lib.django.waffle.switches`.

.. code-block:: python

    from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active

    if switch_is_active(SmarterWaffleSwitches.API_LOGGING):
        ...

In async code, use ``async_switch_is_active()``, because Django doesn't permit database queries there.
"""

# The standard library's logging, not smarter.lib.logging: smarter.lib.logging imports this module
# while it is still initializing, so it can't give this module a logger.
import logging
import time
from importlib import import_module
from typing import TYPE_CHECKING, Optional

from asgiref.sync import sync_to_async
from django.apps import apps
from django.core.exceptions import AppRegistryNotReady
from django.db.models.signals import post_delete, post_save
from django.db.utils import OperationalError, ProgrammingError
from waffle import get_waffle_switch_model
from waffle.utils import get_cache

from smarter.lib.cache.exceptions import CACHE_EXCEPTIONS
from smarter.lib.logging.waffle_switched_logger import WaffleSwitchedLoggerWrapper

from .ready import is_database_ready
from .switches import smarter_waffle_switches

if TYPE_CHECKING:
    from waffle.models import AbstractBaseSwitch

logger = WaffleSwitchedLoggerWrapper(logging.getLogger(__name__))

# Also catch driver-specific DB errors for lower-level connector failures.
try:
    MySQLdbOperationalError = import_module("MySQLdb").OperationalError
except ImportError:
    MySQLdbOperationalError = None

try:
    mariadb = import_module("mariadb")
    MariaDBOperationalError = mariadb.OperationalError
    MariaDBProgrammingError = mariadb.ProgrammingError
except ImportError:
    MariaDBOperationalError = None
    MariaDBProgrammingError = None


SWITCH_CACHE_SECONDS = 5
"""
The period for which a process caches the state of a switch, in seconds.

A switched logger checks its switch in every log call, often dozens of times per request. Waffle's own cache is in
Redis, so that each check would require a network request. Saving or deleting a switch clears the in-process cache of
the current process immediately. Other processes detect the change when their entries expire.
"""

_switch_cache: dict[str, tuple[bool, float]] = {}
"""The cached state of each switch, and the :func:`time.monotonic` time at which it expires."""


DB_EXCEPTIONS: tuple[type[BaseException], ...] = (OperationalError, ProgrammingError)
"""The database errors that prevent a switch from being read, including those of the installed database drivers."""
for _driver_error in (MySQLdbOperationalError, MariaDBOperationalError, MariaDBProgrammingError):
    if _driver_error is not None:
        DB_EXCEPTIONS += (_driver_error,)

DB_CONNECTION_EXCEPTIONS: tuple[type[BaseException], ...] = (OperationalError,)
"""
The database errors that indicate that the server is unavailable, e.g. while its pod restarts.

:func:`switch_is_active` logs them as a warning without a stack trace. The other :data:`DB_EXCEPTIONS`, e.g. for a
missing ``waffle_switch`` table, are logged as errors.
"""
for _driver_error in (MySQLdbOperationalError, MariaDBOperationalError):
    if _driver_error is not None:
        DB_CONNECTION_EXCEPTIONS += (_driver_error,)

SWITCH_NOT_READY_EXCEPTIONS: tuple[type[BaseException], ...] = (*DB_EXCEPTIONS, AppRegistryNotReady)
"""
The exceptions for which a switch is considered inactive.

They consist of :data:`DB_EXCEPTIONS` and the exception that Django raises if the app registry isn't ready.
"""


def switch_from_database(switch_name: str) -> bool:
    """
    Return the state of a switch from the database, without using waffle's cache.

    :func:`switch_is_active` uses it while Redis is unavailable. Middleware and loggers check switches in every request,
    so all requests, including the readiness probe, would otherwise fail during a Redis outage.

    :param switch_name: The name of the switch.
    :returns: True if the switch is active. If it isn't in the database, its default state is returned.
    """
    switch = get_waffle_switch_model().objects.filter(name=switch_name).first()
    if switch is None:
        defaults = smarter_waffle_switches.switches[switch_name]  # type: ignore[index]
        return bool(defaults.default)
    return bool(switch.active)


def cached_switch_state(switch_name: str) -> Optional[bool]:
    """
    Return the state of a switch from the in-process cache.

    This function doesn't access Redis or the database, and can therefore be called from async code.

    :param switch_name: The name of the switch.
    :returns: The state, or None if it isn't cached or has expired.
    """
    if not isinstance(switch_name, str):
        return None
    cached = _switch_cache.get(switch_name)
    if cached is None:
        return None
    is_active, expires_at = cached
    if expires_at <= time.monotonic():
        return None
    return is_active


def clear_switch_cache(*args, **kwargs) -> None:
    """
    Clear the in-process cache.

    This function is a receiver of the ``post_save`` and ``post_delete`` signals of waffle's ``Switch`` model, which are
    sent when a switch is changed in the admin or with ``waffle.testutils.override_switch``.

    :param args: Ignored.
    :param kwargs: The arguments of the signal, which are ignored.
    """
    _switch_cache.clear()


post_save.connect(clear_switch_cache, sender="waffle.Switch", dispatch_uid="smarter_clear_switch_cache_on_save")
post_delete.connect(clear_switch_cache, sender="waffle.Switch", dispatch_uid="smarter_clear_switch_cache_on_delete")


def create_missing_switch(switch_name: str) -> "AbstractBaseSwitch":
    """
    Create a switch that isn't in the database, with its default state and comment.

    django-waffle itself creates missing switches with the global ``WAFFLE_SWITCH_DEFAULT`` setting, i.e. as inactive.
    If a switch were checked before ``manage.py initialize_waffle`` runs, e.g. by middleware during the initial
    migration, it would remain inactive regardless of its default, since ``initialize_waffle`` creates only switches
    that don't exist.

    :param switch_name: The name of a switch in :class:`SmarterWaffleSwitches`.
    :returns: The switch, which is an instance of the model in the ``WAFFLE_SWITCH_MODEL`` setting, by default
        :class:`waffle.models.Switch`.
    """
    defaults = smarter_waffle_switches.switches[switch_name]  # type: ignore[index]
    switch, created = get_waffle_switch_model().objects.get_or_create(
        name=switch_name, defaults={"active": defaults.default, "note": defaults.comment}
    )
    get_cache().set(switch._cache_key(switch_name), switch)  # pylint: disable=protected-access
    if created:
        logger.info(
            "created missing switch %s, active=%s",
            switch_name,
            switch.active,
        )
    return switch


def switches_can_be_read(switch_name: str) -> bool:
    """
    Return whether the current process can read switches from the database.

    This isn't possible before the app registry and the database are ready, or in a pod that doesn't connect to the
    platform's database (``smarter_settings.connects_to_platform_database``). The tool workers have no access to a
    database, and a query would block until the connection times out. The backup Job and the bastion have no credentials
    for the platform's database, and each query would cause a failed login.

    :param switch_name: The name of the switch, for log messages.
    :returns: True if the switch can be read.
    """
    # imported here: smarter.common.conf imports the logger, which imports this module.
    # pylint: disable=import-outside-toplevel
    from smarter.common.conf import smarter_settings

    # a pod that doesn't connect to the platform's database: each switch is off, without a query.
    if not smarter_settings.connects_to_platform_database:
        return False

    # Prevent model access before Django app registry is ready
    if not apps.ready:
        logger.warning("App registry not ready, assuming switch %s is inactive.", switch_name)
        return False

    try:
        if not is_database_ready():
            logger.debug("Database not ready, assuming switch %s is inactive.", switch_name)
            return False
    # pylint: disable=broad-except
    except Exception as e:
        logger.warning("Error checking database readiness: %s", e, exc_info=True)
        return False
    return True


def _read_switch_state(switch_name: str) -> bool:
    """
    Return the state of a switch from waffle, or from the database if the cache is unavailable.

    A missing switch is created (:func:`create_missing_switch`).

    :param switch_name: The name of a switch in :class:`SmarterWaffleSwitches`.
    :returns: True if the switch is active.
    """
    try:
        switch = get_waffle_switch_model().get(switch_name)
        if not switch.pk:
            switch = create_missing_switch(switch_name)
        is_active = switch.is_active()
    except CACHE_EXCEPTIONS as e:
        # one line, no traceback: Redis being away is an outage to report, not a bug to debug.
        logger.warning("the cache failed, reading switch %s from the database: %s", switch_name, e)
        is_active = switch_from_database(switch_name)
    return is_active


def switch_is_active(switch_name: str) -> bool:
    """
    Return whether a waffle switch is active.

    Use this function, rather than waffle's own, throughout the codebase. It caches the state for
    :data:`SWITCH_CACHE_SECONDS`, and handles an unavailable cache or database.

    **Example**

    .. code-block:: python

        from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active

        if switch_is_active(SmarterWaffleSwitches.API_LOGGING):
            print("API logging is enabled.")

    :param switch_name: The name of a switch in :class:`SmarterWaffleSwitches`.
    :returns: True if the switch is active. False if it is inactive or unknown, or if the app registry or the database
        isn't ready.
    """
    # The remembered state comes first: this runs on every log call of a switched logger.
    # A state is only remembered after the apps and the database were ready.
    cached = cached_switch_state(switch_name)
    if cached is not None:
        return cached

    if not switches_can_be_read(switch_name):
        return False
    if not isinstance(switch_name, str):
        logger.error("switch_name must be a string, got %s", type(switch_name).__name__)
        return False
    if switch_name not in smarter_waffle_switches.all_set:
        logger.error("switch_name '%s' is not a valid SmarterWaffleSwitches attribute", switch_name)
        return False
    try:
        is_active = _read_switch_state(switch_name)
        _switch_cache[switch_name] = (is_active, time.monotonic() + SWITCH_CACHE_SECONDS)
        return is_active
    except DB_CONNECTION_EXCEPTIONS as e:
        # one line, no traceback: the database being away is an outage to report, not a bug to debug.
        logger.warning("the database is unavailable, assuming switch %s is inactive: %s", switch_name, e)
        return False
    except SWITCH_NOT_READY_EXCEPTIONS as e:
        logger.error("Database not ready, App Registry not ready, or switch does not exist: %s", e, exc_info=True)
        return False


async def async_switch_is_active(switch_name: str) -> bool:
    """
    Asynchronous version of :func:`switch_is_active`.

    Under ASGI, use this function in async code, since the database can't be accessed from the event loop. A cached
    state is returned immediately. Otherwise, the switch is read in Django's thread-sensitive executor, which is a
    single thread shared by all requests.

    :param switch_name: The name of a switch in :class:`SmarterWaffleSwitches`.
    :returns: True if the switch is active.
    """
    cached = cached_switch_state(switch_name)
    if cached is not None:
        return cached
    return await sync_to_async(switch_is_active, thread_sensitive=True)(switch_name)
