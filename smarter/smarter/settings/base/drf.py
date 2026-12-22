"""Django REST Framework settings: authentication, permission, parser and throttle classes."""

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
        "smarter.apps.core.platform.api.throttling.SmarterAnonRateThrottle",
        "smarter.apps.core.platform.api.throttling.SmarterUserRateThrottle",
    ],
}
"""
The Django REST Framework configuration for Smarter, including default authentication classes,.

permission classes, parser classes and throttle classes. The throttle rates are
``smarter_settings.app_api_throttle_rate_anon`` and ``smarter_settings.app_api_throttle_rate_user``.
See :mod:`smarter.apps.core.platform.api.throttling`.

Do not change these values unless you know what you are doing. Even then, it's probably a bad idea.

See: https://www.django-rest-framework.org/api-guide/settings/
"""
