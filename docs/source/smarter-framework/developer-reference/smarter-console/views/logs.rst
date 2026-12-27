Logs
======

The console shows what the server is doing in two ways, and this code serves both:

- **The server log** streams log records to the browser as they are written. Any signed-in user can read it in Smarter
  Chat's Console, in the workbench, and in the Prompt Passthrough's Server Logs tab.
- **The terminal** is a bash shell in the server's own container. It holds every credential that the server has, so only a
  superuser can open it.

A setting turns each of them on for an installation: ``SMARTER_APP_CONSOLE_SERVER_LOGS_ENABLE`` for the log, which the
``ENABLE_WEB_CONSOLE_SERVER_LOGS`` switch can also hide at run time, and
``smarter_settings.app_console_terminal_enable`` for the terminal.

.. toctree::
   :maxdepth: 1

   logs/api
   logs/names
   logs/reactapp
   logs/urls
