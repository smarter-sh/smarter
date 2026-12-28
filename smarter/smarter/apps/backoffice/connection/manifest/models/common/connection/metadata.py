"""
The Pydantic model of the ``metadata`` section in the manifest of a connection of either kind.

It adds no fields to the metadata that every SAM resource has: a name, a description, a version, tags and annotations.
The brokers build it from a connection in the database, for the ``describe`` command.
"""

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase


class SAMConnectionCommonMetadata(AbstractSAMMetadataBase):
    """
    The ``metadata`` of a connection.

    An ApiPlugin or SqlPlugin names the connection in its ``spec.connection``.
    """
