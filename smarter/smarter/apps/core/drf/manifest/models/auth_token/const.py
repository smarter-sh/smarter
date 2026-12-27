"""
The name of the manifest kind that describes an API key, ``SmarterAuthToken``.

A user writes it as the ``kind`` of a manifest. The models of this package begin the description of each field with
``MANIFEST_KIND``, and the broker reports it as its own kind. The value comes from ``SAMKinds``, which defines the names
of all kinds, so that no other module has to repeat the text.
"""

from smarter_types import SAMKinds

MANIFEST_KIND = SAMKinds.AUTH_TOKEN.value
