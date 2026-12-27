Logs API
====================

Two connections keep the browser up to date:

- :doc:`Streams <api/streams>` sends the server's log as Server-Sent Events. A client can ask for a minimum level with
  ``?level=DEBUG``, and for the records of a single request with ``?request_id=``.
- :doc:`Consumers <api/consumers>` is the terminal's WebSocket. It passes keystrokes to a bash shell and the shell's output
  back. A connection needs a superuser and a ticket that works once, and is refused otherwise.

.. toctree::
   :maxdepth: 1

   api/consumers
   api/streams
