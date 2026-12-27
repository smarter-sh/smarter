"""
The signal with which the broker of API key manifests announces that it is ready to work.

A broker carries out commands such as ``smarter apply`` on a manifest. It is ready once it knows who sent the request
and which resource it is about. The broker of the kind ``SmarterAuthToken`` then sends :data:`broker_ready`, and
:func:`~smarter.apps.core.drf.receivers.log_broker_ready` logs it, which helps to diagnose a manifest that isn't
applied.

An API key has no signal of its own for being created, changed or deleted: Django's ``post_save`` and ``post_delete``
serve that purpose. The signals that report each use of a key, successful or not, are in
:mod:`smarter.apps.core.platform.api.signals`.
"""

from django.dispatch import Signal

broker_ready = Signal()
"""
Sent when a broker of the kind ``SmarterAuthToken`` becomes ready to process commands, once per broker.

Its receivers get one argument, ``broker``, which is the broker. The broker sends the signal from its ``ready``
property::

    self.send_broker_ready(broker_ready)
"""
