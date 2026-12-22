"""Authentication settings: the backends, Python Social Auth, login urls and password validators."""

import urllib.parse

from smarter.common.conf import smarter_settings

# https://python-social-auth.readthedocs.io/en/latest/configuration/django.html
# https://docs.djangoproject.com/en/6.0/ref/settings/#auth-password-validators

AUTHENTICATION_BACKENDS = [
    "social_core.backends.google.GoogleOAuth2",
    "social_core.backends.github.GithubOAuth2",
    "django.contrib.auth.backends.ModelBackend",
]
"""
The authentication backends for Smarter, including social authentication.

Google's and GitHub's, and Django's model backend. Smarter additionally implements its own
key-based REST API authentication backend.

A deployment overrides them with ``DJANGO_AUTHENTICATION_BACKENDS``, comma-separated, e.g. the
multitenant backends in ``smarter.lib.social_core.backends.multitenant`` (see
:mod:`smarter.settings.utils.overrides`).

See:

- https://docs.djangoproject.com/en/6.0/ref/settings/#authentication-backends
- https://docs.smarter.sh/smarter-framework/developer-reference/smarter-drf.html
"""

SOCIAL_AUTH_CREATE_USERS = False
"""
A boolean that determines whether to automatically create user accounts.

when a user authenticates via a social authentication provider.

IMPORTANT: Smarter defaults this to False for security reasons to prevent
what is effectively random virtually-anonymous user account creation via
social authentication. User accounts should be created via the Smarter
platform console by an administrator, then linked to social authentication
providers as needed.

SETTING THIS TO TRUE IS A SECURITY AND A FINANCIAL RISK BECAUSE IT
WILL ALLOW ANY USERS (E.G. BOTNETS) TO CREATE ACCOUNTS AND ACCESS PAID
SERVICES WITHOUT RESTRICTION OR OVERSIGHT.
"""

SOCIAL_AUTH_PIPELINE = (
    # Get the information we can about the user and return it in a simple
    # format to create the user instance later. On some cases the details are
    # already part of the auth response from the provider, but sometimes this
    # could hit a provider API.
    "social_core.pipeline.social_auth.social_details",
    # Get the social uid from whichever service we're authing thru. The uid is
    # the unique identifier of the given user in the provider.
    "social_core.pipeline.social_auth.social_uid",
    # Verifies that the current auth process is valid within the current
    # project, this is where emails and domains whitelists are applied (if
    # defined).
    "social_core.pipeline.social_auth.auth_allowed",
    # Checks if the current social-account is already associated in the site.
    "social_core.pipeline.social_auth.social_user",
    # Make up a username for this person, appends a random string at the end if
    # there's any collision.
    "social_core.pipeline.user.get_username",
    # Send a validation email to the user to verify its email address.
    # 'social_core.pipeline.mail.mail_validation',
    # Associates the current social details with another user account with
    # a similar email address.
    "social_core.pipeline.social_auth.associate_by_email",
    # Create a user account if we haven't found one yet.
    "smarter.apps.core.account.auth.pipeline.create_user",
    # Create the record that associated the social account with this user.
    "social_core.pipeline.social_auth.associate_user",
    # Populate the extra_data field in the social record with the values
    # specified by settings (and the default ones like access_token, etc).
    "social_core.pipeline.social_auth.load_extra_data",
    # Update the user record with any changed info from the auth service.
    "smarter.apps.core.account.auth.pipeline.user_details",
    # Custom: Redirect inactive accounts before finalizing login
    "smarter.apps.core.account.auth.pipeline.redirect_inactive_account",
)

SOCIAL_AUTH_GOOGLE_OAUTH2_KEY = (
    smarter_settings.subsystem_social_auth_google_oauth2_key.get_secret_value()
    if (
        smarter_settings.subsystem_social_auth_google_oauth2_key
        and getattr(smarter_settings.subsystem_social_auth_google_oauth2_key, "_secret_value", None) is not None
    )
    else None
)
"""
Python Social Auth Google OAuth2 client ID for Smarter.

The chain of custody for this secret should be:

GitHub Secrets -> GitHub Actions -> environment variable -> smarter_settings -> Django SOCIAL_AUTH_GOOGLE_OAUTH2_KEY.

See:

    - https://python-social-auth.readthedocs.io/en/latest/backends/google.html
    - smarter_settings.subsystem_social_auth_google_oauth2_key
"""

SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET = (
    smarter_settings.subsystem_social_auth_google_oauth2_secret.get_secret_value()
    if (
        smarter_settings.subsystem_social_auth_google_oauth2_secret
        and getattr(smarter_settings.subsystem_social_auth_google_oauth2_secret, "_secret_value", None) is not None
    )
    else None
)
"""
Python Social Auth Google OAuth2 client secret for Smarter.

The chain of custody for this secret should be:

GitHub Secrets -> GitHub Actions -> environment variable -> smarter_settings -> Django SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET.

See:

    - https://python-social-auth.readthedocs.io/en/latest/backends/google.html
    - smarter_settings.subsystem_social_auth_google_oauth2_secret
"""

SOCIAL_AUTH_GOOGLE_OAUTH2_REDIRECT_URI = urllib.parse.urljoin(
    smarter_settings.environment_url, "/social-auth/complete/google-oauth2/"
)
"""
The redirect URI for Google OAuth2 social authentication in Smarter.

Do not change this value unless you know what you are doing.

See:

    - https://python-social-auth.readthedocs.io/en/latest/backends/google.html
    - smarter_settings.environment_url
"""

SOCIAL_AUTH_GOOGLE_OAUTH2_SCOPE = ["openid", "email", "profile"]
"""
The OAuth2 scopes for Google social authentication in Smarter.

See: https://python-social-auth.readthedocs.io/en/latest/backends/google.html
"""

SOCIAL_AUTH_GITHUB_KEY = (
    smarter_settings.subsystem_social_auth_github_key.get_secret_value()
    if (
        smarter_settings.subsystem_social_auth_github_key
        and getattr(smarter_settings.subsystem_social_auth_github_key, "_secret_value", None) is not None
    )
    else None
)
"""
Python Social Auth GitHub OAuth2 client ID for Smarter.

The chain of custody for this secret should be:

GitHub Secrets -> GitHub Actions -> environment variable -> smarter_settings -> Django SOCIAL_AUTH_GITHUB_KEY.

See:

    - https://python-social-auth.readthedocs.io/en/latest/backends/github.html
    - smarter_settings.subsystem_social_auth_github_key
"""

SOCIAL_AUTH_GITHUB_SECRET = (
    smarter_settings.subsystem_social_auth_github_secret.get_secret_value()
    if (
        smarter_settings.subsystem_social_auth_github_secret
        and getattr(smarter_settings.subsystem_social_auth_github_secret, "_secret_value", None) is not None
    )
    else None
)
"""
Python Social Auth GitHub OAuth2 client secret for Smarter.

The chain of custody for this secret should be:

GitHub Secrets -> GitHub Actions -> environment variable -> smarter_settings -> Django SOCIAL_AUTH_GITHUB_SECRET.

See:

    - https://python-social-auth.readthedocs.io/en/latest/backends/github.html
    - smarter_settings.subsystem_social_auth_github_secret
"""

SOCIAL_AUTH_LINKEDIN_OAUTH2_KEY = (
    smarter_settings.subsystem_social_auth_linkedin_oauth2_key.get_secret_value()
    if (
        smarter_settings.subsystem_social_auth_linkedin_oauth2_key
        and getattr(smarter_settings.subsystem_social_auth_linkedin_oauth2_key, "_secret_value", None) is not None
    )
    else None
)
"""
Python Social Auth LinkedIn OAuth2 client ID for Smarter.

The chain of custody for this secret should be:

GitHub Secrets -> GitHub Actions -> environment variable -> smarter_settings -> Django SOCIAL_AUTH_LINKEDIN_OAUTH2_KEY.

See:

    - https://python-social-auth.readthedocs.io/en/latest/backends/linkedin.html
    - smarter_settings.subsystem_social_auth_linkedin_oauth2_key
"""
SOCIAL_AUTH_LINKEDIN_OAUTH2_SECRET = (
    smarter_settings.subsystem_social_auth_linkedin_oauth2_secret.get_secret_value()
    if (
        smarter_settings.subsystem_social_auth_linkedin_oauth2_secret
        and getattr(smarter_settings.subsystem_social_auth_linkedin_oauth2_secret, "_secret_value", None) is not None
    )
    else None
)
"""
Python Social Auth LinkedIn OAuth2 client secret for Smarter.

NOTE: (Nov-2025) LinkedIn has deprecated OAuth2 client secrets for security reasons. The Smarter reference
cloud platform is no longer using LinkedIn OAuth2 for social authentication, but the configuration settings remain
here for backward compatibility with existing Smarter deployments that may still be using LinkedIn OAuth2.

The chain of custody for this secret should be:
GitHub Secrets -> GitHub Actions -> environment variable -> smarter_settings -> Django SOCIAL_AUTH_LINKEDIN_OAUTH2_SECRET.

See:

    - https://python-social-auth.readthedocs.io/en/latest/backends/linkedin.html
    - smarter_settings.subsystem_social_auth_linkedin_oauth2_secret
"""

SOCIAL_AUTH_LINKEDIN_OAUTH2_SCOPE = ["openid", "profile", "email"]
"""
The OAuth2 scopes for LinkedIn social authentication in Smarter.

NOTE: (Nov-2025) LinkedIn has deprecated OAuth2 client secrets for security reasons. The Smarter reference
cloud platform is no longer using LinkedIn OAuth2 for social authentication, but the configuration settings remain
here for backward compatibility with existing Smarter deployments that may still be using LinkedIn OAuth2.

See: https://python-social-auth.readthedocs.io/en/latest/backends/linkedin.html
"""


SOCIAL_AUTH_LINKEDIN_OAUTH2_FIELD_SELECTORS = ["id", "first-name", "last-name", "email-address"]
"""
The OAuth2 field selectors for LinkedIn social authentication in Smarter.

NOTE: (Nov-2025) LinkedIn has deprecated OAuth2 client secrets for security reasons. The Smarter reference
cloud platform is no longer using LinkedIn OAuth2 for social authentication, but the configuration settings remain
here for backward compatibility with existing Smarter deployments that may still be using LinkedIn OAuth2.

See: https://python-social-auth.readthedocs.io/en/latest/backends/linkedin.html
"""

SOCIAL_AUTH_LINKEDIN_OAUTH2_REDIRECT_URI = urllib.parse.urljoin(
    smarter_settings.environment_url, "/social-auth/complete/linkedin-oauth2/"
)
"""
The redirect URI for LinkedIn OAuth2 social authentication in Smarter.

NOTE: (Nov-2025) LinkedIn has deprecated OAuth2 client secrets for security reasons. The Smarter reference
cloud platform is no longer using LinkedIn OAuth2 for social authentication, but the configuration settings remain
here for backward compatibility with existing Smarter deployments that may still be using LinkedIn OAuth2.

Do not change this value unless you know what you are doing.

See:

    - https://python-social-auth.readthedocs.io/en/latest/backends/linkedin.html
    - smarter_settings.environment_url
"""

SOCIAL_AUTH_LINKEDIN_OAUTH2_EXTRA_DATA = [
    ("id", "id"),
    ("firstName", "first_name"),
    ("lastName", "last_name"),
    ("emailAddress", "email_address"),
]
"""
The extra data fields to retrieve from LinkedIn during social authentication in Smarter.

NOTE: (Nov-2025) LinkedIn has deprecated OAuth2 client secrets for security reasons. The Smarter reference
cloud platform is no longer using LinkedIn OAuth2 for social authentication, but the configuration settings remain
here for backward compatibility with existing Smarter deployments that may still be using LinkedIn OAuth2.

See: https://python-social-auth.readthedocs.io/en/latest/backends/linkedin.html
"""

SOCIAL_AUTH_ADMIN_USER_SEARCH_FIELDS = ["username", "first_name", "email"]
"""
The user fields that can be searched in the Django admin interface for social authentication users.

See: https://python-social-auth.readthedocs.io/en/latest/configuration/django.html#admin-integration
"""

LOGIN_URL = "/login/"
"""
The URL to redirect users to for login.

Default is '/login/'. Do not change this
value unless you know what you are doing.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#login-url
"""

LOGIN_REDIRECT_URL = "/"
"""
The URL to redirect users to after successful login.

Default is '/'.
Do not change this value unless you know what you are doing.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#login-redirect-url
"""

LOGOUT_REDIRECT_URL = "/"
"""
The URL to redirect users to after logout.

Default is '/'.
Do not change this value unless you know what you are doing.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#logout-redirect-url
"""


AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]
"""
The password validation settings for Smarter, using Django's built-in.

password validators. These validators help ensure that user passwords
meet minimum security requirements. These rules should be sufficient
for most use cases, but can be customized as needed.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#auth-password-validators
"""
