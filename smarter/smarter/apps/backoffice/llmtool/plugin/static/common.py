"""The logging switch that the modules of the StaticPlugin share."""

from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active


# pylint: disable=W0613
def should_log(level):
    """
    Return whether this module logs: while the PLUGIN_LOGGING waffle switch is on.

    :param level: The level of the message, not used.
    :returns: True if the module's messages are logged.
    """
    return switch_is_active(SmarterWaffleSwitches.PLUGIN_LOGGING)
