"""
Feature flags, based on the switches of django-waffle.

**Features**

- A fixed set of switches, defined in :class:`SmarterWaffleSwitches`.
- An in-process cache, which stores the state of each switch for a few seconds, in addition to waffle's own Redis cache.
- A database readiness check. While the database isn't available, all switches are inactive (False).
- An admin class for the switches, :class:`SmarterSwitchAdmin`.

.. important::

    Add new switches to :class:`SmarterWaffleSwitches`. Each deployment verifies that all of them exist in the
    database. If a switch is checked before it exists, it is created with its default state.

**Example**

.. code-block:: python

    from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active

    if switch_is_active(SmarterWaffleSwitches.ACCOUNT_LOGGING):
        print("Account logging is enabled.")

See the `documentation of django-waffle <https://waffle.readthedocs.io/en/stable/>`_.
"""

from typing import TYPE_CHECKING

from .is_active import async_switch_is_active, switch_is_active
from .ready import is_database_ready
from .switches import (
    SmarterWaffleSwitch,
    SmarterWaffleSwitches,
    smarter_waffle_switches,
)

if TYPE_CHECKING:
    from .admin import SmarterSwitchAdmin


# pylint: disable=C0415
def __getattr__(name):
    """
    Import an attribute of the package on first access, to avoid circular imports.

    :param name: The name of the attribute.
    :returns: The attribute.
    :raises AttributeError: If the package has no such attribute.
    """
    if name == "SmarterSwitchAdmin":
        from .admin import SmarterSwitchAdmin

        return SmarterSwitchAdmin
    if name == "switch_is_active":
        return switch_is_active
    if name == "async_switch_is_active":
        return async_switch_is_active
    if name == "is_database_ready":
        return is_database_ready
    if name == "SmarterWaffleSwitches":
        return SmarterWaffleSwitches
    if name == "smarter_waffle_switches":
        return smarter_waffle_switches
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "SmarterWaffleSwitch",
    "SmarterWaffleSwitches",
    "SmarterSwitchAdmin",
    "switch_is_active",
    "async_switch_is_active",
    "is_database_ready",
    "smarter_waffle_switches",
]
