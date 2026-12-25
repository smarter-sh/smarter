HTTP Shortcuts
==================

.. automodule:: smarter.lib.django.http.shortcuts
    :members:
    :undoc-members:
    :show-inheritance:

Error Pages
-----------

Every urlconf that a host routes to names these views as its ``handler400``, ``handler403``,
``handler404`` and ``handler500``. They are Django's own error pages, which also close the database
connections of the thread that rendered them.

.. automodule:: smarter.lib.django.http.error_handlers
    :members:
    :undoc-members:
    :show-inheritance:

Streaming
---------

.. automodule:: smarter.lib.django.http.streaming
    :members:
    :undoc-members:
    :show-inheritance:

Server-Sent Events
------------------

A view that shows a browser what happens on the platform, as it happens, declares an
:class:`~smarter.lib.django.http.event_stream.EventStreams`, which manages Redis, the open connections and their end.

.. automodule:: smarter.lib.django.http.event_stream
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.lib.django.http.shutdown
    :members:
    :undoc-members:
    :show-inheritance:
