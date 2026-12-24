Smarter Web Console App
=======================

The ``console`` app, :mod:`smarter.apps.backoffice.console`, is the backend of the web console, the single-page React
app whose source is `smarter-sh/smarter-console <https://github.com/smarter-sh/smarter-console>`__. It serves the
console's own api, ``/api/web/console/``: the global search, the detail dialog that every resource list opens, the
diagrams of a resource, the server log stream and the terminal. It also holds the console session
(``/api/web/session/``), the sidebar's links, the report pages and the console's translation catalogs. Its subpackage
:mod:`smarter.apps.backoffice.console.dashboard` holds what only the dashboard page uses: its widgets' views and the
Slack and blog feeds that they show.

.. toctree::
   :maxdepth: 2
   :glob:

   smarter-console/admin
   smarter-console/community
   smarter-console/const
   smarter-console/context_processors
   smarter-console/diagrams
   smarter-console/management
   smarter-console/models
   smarter-console/receivers
   smarter-console/resource_detail
   smarter-console/search
   smarter-console/signals
   smarter-console/tasks
   smarter-console/templatetags
   smarter-console/urls
   smarter-console/views
