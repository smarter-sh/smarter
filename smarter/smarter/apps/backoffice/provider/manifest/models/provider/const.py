"""
The constants of the Provider manifest: its kind.

``MANIFEST_KIND`` is the ``kind`` of a Provider manifest, ``Provider``, from the kinds that smarter-types defines
for every Smarter platform and SDK. The manifest's Pydantic models
(:mod:`~smarter.apps.backoffice.provider.manifest.models.provider.metadata`,
:mod:`~smarter.apps.backoffice.provider.manifest.models.provider.spec`,
:mod:`~smarter.apps.backoffice.provider.manifest.models.provider.status`,
:mod:`~smarter.apps.backoffice.provider.manifest.models.provider.model`) name themselves and their errors after it.
"""

from smarter_types import SAMKinds

MANIFEST_KIND = SAMKinds.PROVIDER.value
"""The ``kind`` of a Provider manifest: ``Provider``."""
