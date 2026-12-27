"""
The name of the manifest kind that describes a credential, ``Secret``.

A user writes it as the ``kind`` of a manifest, and Smarter chooses the broker by it. The models of this package begin
the description of each field with ``MANIFEST_KIND``, and the broker, the serializers and the API's models use it to
identify a Secret among other resources. The value comes from ``SAMKinds``, which defines the names of all kinds, so
that no other module has to repeat the text.
"""

from smarter_types import SAMKinds

MANIFEST_KIND = SAMKinds.SECRET.value
