"""
Django REST Framework settings: how requests to the api are authenticated, authorized, parsed and limited.

They are the defaults of every api view. A view that needs something else, e.g. a public view, sets its own class
attributes, such as ``permission_classes``.
"""

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "smarter.apps.core.platform.api.token_authentication.SmarterTokenAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_PARSER_CLASSES": [
        "rest_framework.parsers.JSONParser",
        "smarter.apps.core.platform.api.parsers.YAMLParser",
        "rest_framework.parsers.FormParser",
        "rest_framework.parsers.MultiPartParser",
    ],
    "DEFAULT_THROTTLE_CLASSES": [
        "smarter.lib.django.throttling.SmarterAnonRateThrottle",
        "smarter.lib.django.throttling.SmarterUserRateThrottle",
    ],
}
"""
The defaults of all api views.

- Authentication: with an API key, by
  :class:`~smarter.apps.core.platform.api.token_authentication.SmarterTokenAuthentication`.
- Permission: only for authenticated users.
- Parsers: JSON, YAML, so that a manifest can be sent as it is, and form data.
- Throttling: separate limits for anonymous and authenticated clients, ``smarter_settings.app_api_throttle_rate_anon``
  and ``smarter_settings.app_api_throttle_rate_user``. See :mod:`smarter.lib.django.throttling`.

A less restrictive default would affect every view that relies on it.

See: https://www.django-rest-framework.org/api-guide/settings/
"""
