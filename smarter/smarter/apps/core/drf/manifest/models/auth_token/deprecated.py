"""
The manifest of the deprecated kind ``SmarterAuthToken``, the former name of the kind ``AuthToken``.

Existing manifests of the former kind continue to work. The model inherits all fields from
:class:`~smarter.apps.core.drf.manifest.models.auth_token.model.SAMAuthToken`.
"""

from smarter_types import SAMKinds

from .model import SAMAuthToken

DEPRECATED_MANIFEST_KIND = SAMKinds.AUTH_TOKEN.value


class SAMSmarterAuthToken(SAMAuthToken):
    """
    The manifest of an API key, under the former name of its kind, ``SmarterAuthToken``.

    .. deprecated:: 1.15.0
        Deprecated on 2027-01-01. Maintenance of this kind stops on that date, and it is planned to be removed on
        2028-01-01. Use the kind ``AuthToken`` instead.

    The two kinds have the same fields and declare the same resource. To migrate a manifest, change its ``kind`` to
    ``AuthToken``. The API keys themselves don't change.
    """
