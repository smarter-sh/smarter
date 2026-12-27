"""The ``metadata`` section of a connection manifest."""

from smarter.apps.core.manifest.models import AbstractSAMMetadataBase


class SAMConnectionCommonMetadata(AbstractSAMMetadataBase):
    """
    The ``metadata`` of a connection.

    An ApiPlugin or SqlPlugin names the connection in its ``spec.connection``.
    """
