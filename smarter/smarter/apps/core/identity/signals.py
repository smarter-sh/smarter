"""
Signals of the identity app.

The brokers of its SAM kinds, Account, User and Budget, send ``broker_ready``. The account app's signals
(:mod:`smarter.apps.core.account.signals`) are about the models that those kinds manage.
"""

from django.dispatch import Signal

broker_ready = Signal()
"""
Signal sent when an Account, User or Budget broker achieves a ready state, once per broker.

Arguments:
    broker: The broker instance that is ready.

Example::

    # a broker sends it once, from its ready property
    self.send_broker_ready(broker_ready)
"""
