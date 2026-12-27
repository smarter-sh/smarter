"""
The broker of the deprecated kind ``Plugin``, the former name of ``StaticPlugin``.

It keeps existing manifests working until the kind is removed, on 2028-01-01. Both kinds are the same plugins, in the
same rows.
"""

from typing import Type

from smarter.apps.backoffice.llmtool.manifest.models.static_plugin.deprecated import (
    DEPRECATED_MANIFEST_KIND,
    SAMPlugin,
)

from .static_plugin import SAMStaticPluginBroker


class SAMPluginBroker(SAMStaticPluginBroker):
    """
    Broker for manifests of the kind ``Plugin``, the former name of the kind ``StaticPlugin``.

    .. deprecated:: 1.15.0
        Deprecated on 2027-01-01. Maintenance of this kind stops on that date, and it is planned to be removed on
        2028-01-01. Use the kind ``StaticPlugin`` and its broker,
        :class:`~smarter.apps.backoffice.llmtool.manifest.brokers.static_plugin.SAMStaticPluginBroker`, instead.

    Both kinds act on the same rows, so a plugin that was applied as one can be described, listed and deleted as the
    other. This broker differs only in the ``kind`` of the manifests that it accepts and returns.
    """

    _pydantic_model: Type[SAMPlugin] = SAMPlugin

    @property
    def kind(self) -> str:
        """
        Return the kind of the manifests that this broker handles.

        :returns: ``Plugin``.
        """
        return DEPRECATED_MANIFEST_KIND


__all__ = ["SAMPluginBroker"]
