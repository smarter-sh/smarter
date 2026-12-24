Signals
=============

Every api view sends ``api_request_initiated``, then ``api_request_completed`` or ``api_request_failed``.
The platform app's receivers log them, with token authentication's signals, by the user's id.

.. automodule:: smarter.apps.core.platform.signals
   :members:
   :undoc-members:
   :show-inheritance:

.. automodule:: smarter.apps.core.platform.receivers
   :members:
   :undoc-members:
   :show-inheritance:
