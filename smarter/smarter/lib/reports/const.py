"""Constants shared by every resource's reports."""

namespace = "reports"
"""
The url namespace, and path, of a resource's reports in the web console's api, e.g. ``/api/web/provider/reports/``.

Each app that reports on its resources mounts its own ``api/web/reports/urls.py`` there, with ``include()``.
"""
