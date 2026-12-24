Signals
========

The SmarterAuthToken broker sends ``broker_ready``, and the receivers keep each user's cached API keys
current, and log a new or deleted key by its public ``key_id``.

.. automodule:: smarter.apps.core.drf.signals
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.core.drf.receivers
    :members:
    :undoc-members:
    :show-inheritance:

Token authentication's signals belong to the platform app, whose receivers log them
(:mod:`smarter.apps.core.platform.receivers`).

.. automodule:: smarter.apps.core.platform.api.signals
    :members:
    :undoc-members:
    :show-inheritance:
