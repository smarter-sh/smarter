"""A placeholder for the aggregation of the history of LLMClients.

Nothing calls it.
"""

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.LLM_CLIENT_LOGGING]
)


def aggregate_llmclient_history():
    """Log a message.

    The aggregation of LLMClient requests into summary records is not implemented.
    """

    # TODO: implement me.
    logger.info("Aggregating llmclient history.")
