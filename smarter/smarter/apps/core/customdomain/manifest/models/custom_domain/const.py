"""
The kind of the CustomDomain manifest, as the manifest's own modules and the list's serializer name it.

A client writes ``kind: CustomDomain`` at the top of a manifest, and Smarter uses the kind to choose the broker that
handles the manifest. ``MANIFEST_KIND`` is that word. It comes from ``SAMKinds``, in the smarter-types package, which
the platform and its Python SDK share, so that both use the same spelling.

The manifest's models use the constant in the descriptions of their fields,
:class:`~smarter.apps.core.customdomain.manifest.brokers.custom_domain.SAMCustomDomainBroker` as its ``kind``, and
:class:`~smarter.apps.core.customdomain.serializers.CustomDomainListSerializer` to identify its rows. The constant has
a module of its own so that all of them can import it without importing each other.
"""

from smarter_types import SAMKinds

MANIFEST_KIND = SAMKinds.CUSTOM_DOMAIN.value
