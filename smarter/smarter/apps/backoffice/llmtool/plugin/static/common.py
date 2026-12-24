"""The logging switch that the modules of the StaticPlugin share."""

from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active


# pylint: disable=W0613
def should_log(level):
    """Check if logging should be done based on the waffle switch."""
    return switch_is_active(SmarterWaffleSwitches.PLUGIN_LOGGING)
