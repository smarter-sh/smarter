"""
The kind of the SqlConnection manifest.

The manifest's models, the broker and the serializer import it from here, and the value itself comes from the
``smarter-types`` package, which the platform shares with its SDKs.
"""

from smarter_types import SAMKinds

MANIFEST_KIND = SAMKinds.SQL_CONNECTION.value
"""The value of ``kind`` in the manifest, ``SqlConnection``."""
