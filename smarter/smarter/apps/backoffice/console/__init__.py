"""
The backend of the web console, the single-page React app of smarter-sh/smarter-console.

Its label is ``console``. It serves the console's api at ``/api/web/console/`` (:mod:`.views.api.urls`), the console
session at ``/api/web/session/`` (:mod:`.session`), the console's pages at ``/dashboard/`` (:mod:`.views.urls`), the
sidebar (:mod:`.context_processors`), the resource detail dialog (:mod:`.resource_detail`), the global search
(:mod:`.search`), the diagrams of a resource (:mod:`.diagrams`), the reports (:mod:`.reports`), the server log stream
and the terminal (:mod:`.views.terminal_emulator`). What only the dashboard page uses is in :mod:`.dashboard`.
"""
