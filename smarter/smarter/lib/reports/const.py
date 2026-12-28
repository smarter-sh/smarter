"""
The name that the URLs of all usage reports have in common.

Several apps have usage reports of their resources. All of them use :data:`namespace`, so that the web console can build
the URL of a report from the name of the app.
"""

namespace = "reports"
"""
The url namespace, and path, of the usage reports in the web console's api, e.g. ``/api/web/provider/reports/``.

Each app with reports includes its ``api/web/reports/urls.py`` under this path.
"""
