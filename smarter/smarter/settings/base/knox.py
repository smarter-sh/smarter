"""
Settings of django-rest-knox, which creates and stores the API keys of the platform.

knox stores only a hash of each key, so the key itself is shown only once, when it is created. Smarter extends the model
of the package with a name, a description and other fields. See :mod:`smarter.apps.core.drf.models`.
"""

KNOX_TOKEN_MODEL = "knox.AuthToken"
"""
The model of the tokens, which is the default of the package.

``SmarterAuthToken`` extends this model instead of replacing it, so the setting must not change.
"""
