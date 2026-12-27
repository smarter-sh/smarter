"""
The signal with which the brokers of Account, User and Budget manifests announce that they are ready to work.

A broker carries out commands such as ``smarter apply`` on one manifest. When it can process them, it sends
:data:`broker_ready`, once, and :mod:`smarter.apps.core.identity.receivers` logs it, which helps to diagnose a manifest
that isn't applied.

What happens to the accounts, users and budgets themselves is announced elsewhere. The signals of a new user or an
exceeded budget are sent whichever way the change was made, with a manifest or in the web console, and are in
:mod:`smarter.apps.core.account.signals`.
"""

from django.dispatch import Signal

broker_ready = Signal()
"""
Sent when an Account, User or Budget broker becomes ready to process commands, once per broker.

Its receivers get one argument, ``broker``, which is the broker. The broker sends the signal from its ``ready``
property::

    self.send_broker_ready(broker_ready)
"""
