"""
The constants of the Provider manifest: its kind.

``MANIFEST_KIND`` is the ``kind`` of a Provider manifest, ``Provider``, from the kinds that smarter-types defines
for every Smarter platform and SDK. The manifest's Pydantic models (:mod:`.metadata`, :mod:`.spec`, :mod:`.status`,
:mod:`.model`) name themselves and their errors after it.
"""

from smarter_types import SAMKinds

MANIFEST_KIND = SAMKinds.PROVIDER.value
