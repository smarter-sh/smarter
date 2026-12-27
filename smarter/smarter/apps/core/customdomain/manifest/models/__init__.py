"""
The Pydantic models of the customdomain app's manifests, by kind.

The models validate a manifest before anything is saved, and the JSON Schema of the kind is generated from them. The app
has one kind, ``CustomDomain``, whose models are in
:mod:`~smarter.apps.core.customdomain.manifest.models.custom_domain`.
"""
