"""
Provides the Pydantic model of the deprecated kind ``Plugin``, the former name of the kind ``StaticPlugin``.

The two kinds have the same manifest but for ``kind``, and create the same plugin. New manifests use ``StaticPlugin``.
"""

from smarter_types import SAMKinds

from .model import SAMStaticPlugin

DEPRECATED_MANIFEST_KIND = SAMKinds.STATIC_PLUGIN.value
"""The deprecated manifest's ``kind``: ``Plugin``."""


class SAMPlugin(SAMStaticPlugin):
    """
    The manifest of a static plugin, under the former name of its kind, ``Plugin``.

    .. deprecated:: 1.15.0
        Deprecated on 2027-01-01. Maintenance of this kind stops on that date, and it is planned to be removed on
        2028-01-01. Use the kind ``StaticPlugin`` instead.

    The two kinds have the same fields and declare the same resource. To migrate a manifest, change its ``kind`` to
    ``StaticPlugin``.
    """
