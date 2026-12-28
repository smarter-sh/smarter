"""
Provides the ``apiVersion`` of the manifests that the cli api reads and writes.

The cli api's views pass it to the broker of each request's kind: see
:class:`~smarter.apps.backoffice.api.v1.cli.views.base.CliBaseApiView`. The versions that a manifest may declare are in
:class:`~smarter.common.api.SmarterApiVersions`.
"""

from smarter.common.api import SmarterApiVersions

SMARTER_API_VERSION = SmarterApiVersions.V1
"""The current version, ``smarter.sh/v1``."""
