Smarter Logging
================

``smarter.lib.logging`` extends Python's standard logging, so that one log can serve both the operators of a busy platform
and a user who is debugging a single prompt.

- **Switches**: a component's detailed logging is turned on and off at run time with a Waffle switch, without a new
  deployment. See :doc:`logging/waffle-switched-logging`.
- **Traceable messages**: every message starts with the dotted path of the code that wrote it. See the
  :doc:`logging/logging-style-guide`.
- **Live streams**: records are published to Redis, labelled with the request or the job that caused them, and the web
  console shows them as they arrive. See :doc:`logging/streaming-log-handler` and :doc:`logging/middleware`.
- **Files**: a job can write a log file of its own. See :doc:`logging/streaming-file-handler`.
- **Filters**: health checks are left out of the access log, and sensitive query parameters are masked. See
  :doc:`logging/filters`.

Users can read the platform's log in the web console, so a log message must never contain a secret, a credential or
personal data.

Logging Technical References
-----------------------------

.. toctree::
   :maxdepth: 1
   :caption: Technical References

   logging/filters
   logging/logging-style-guide
   logging/streaming-log-handler
   logging/streaming-file-handler
   logging/middleware
   logging/utils
   logging/waffle-switched-logging
