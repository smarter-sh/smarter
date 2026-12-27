"""
The Pydantic models of the API Keys app's manifests, by kind.

A manifest describes a resource in YAML, and its models define which manifests are valid. This app has one kind,
``SmarterAuthToken``, which describes an API key. Its models are in ``auth_token``, beginning with
:class:`~smarter.apps.core.drf.manifest.models.auth_token.model.SAMSmarterAuthToken`.
"""
