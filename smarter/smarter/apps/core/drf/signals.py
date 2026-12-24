"""
Signals of the drf app, whose SAM kind is the API key (SmarterAuthToken).

Token authentication's signals are :mod:`smarter.apps.core.platform.api.signals`.
"""

from django.dispatch import Signal

broker_ready = Signal()
"""
Signal sent when a SmarterAuthToken broker achieves a ready state, once per broker.

Arguments:
    broker: The broker instance that is ready.

Example::

    # a broker sends it once, from its ready property
    self.send_broker_ready(broker_ready)
"""
