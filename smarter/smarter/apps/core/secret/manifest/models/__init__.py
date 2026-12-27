"""
The Pydantic models of the secret app's manifests, by kind.

The models validate a manifest before anything is saved, and the JSON Schema of the kind is generated from them. They
also mask the credential when a manifest is returned to a client. The app has one kind, ``Secret``, whose models are
in :mod:`~smarter.apps.core.secret.manifest.models.secret`.
"""
