"""
Authentication settings: how users sign in to the web console.

Users sign in with a password, or with an account of a social provider, by default Google or GitHub. `python-social-auth
<https://python-social-auth.readthedocs.io/>`__ implements the social sign-in. It reads settings whose names consist of
``SOCIAL_AUTH``, the name of the backend and the name of the option, e.g. ``SOCIAL_AUTH_GOOGLE_OAUTH2_KEY``.

To offer a provider, an operator registers the platform with it, and sets the client id and the client secret that the
provider issues, e.g. ``SMARTER_SUBSYSTEM_SOCIAL_AUTH_GITHUB_KEY`` and ``SMARTER_SUBSYSTEM_SOCIAL_AUTH_GITHUB_SECRET``.
See :mod:`smarter.common.conf.settings.integrations`.

Requests to the api are authenticated with API keys instead. See :mod:`smarter.settings.base.drf`.
"""

import urllib.parse

from smarter.common.conf import smarter_settings

AUTHENTICATION_BACKENDS = [
    "social_core.backends.google.GoogleOAuth2",
    "social_core.backends.github.GithubOAuth2",
    "django.contrib.auth.backends.ModelBackend",
]
"""
The authentication backends, which Django tries in this order: Google, GitHub, and Django's own passwords.

A deployment can replace them with ``DJANGO_AUTHENTICATION_BACKENDS``, a comma-separated list, e.g. to use the
multitenant backends in :mod:`smarter.apps.core.account.auth.multitenant`. See :mod:`smarter.settings.utils.overrides`.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#authentication-backends
"""

SOCIAL_AUTH_CREATE_USERS = False
"""
This setting has no effect: neither python-social-auth nor Smarter reads it.

Smarter creates a user on their first social sign-in, whatever its value. The user is inactive, and can't use the
platform until an administrator activates them. This prevents strangers and bots from using paid services. See
:func:`smarter.apps.core.account.auth.pipeline.create_user` and
:func:`smarter.apps.core.account.auth.pipeline.redirect_inactive_account`, both of which are in
:data:`SOCIAL_AUTH_PIPELINE`.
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
"""
The functions that python-social-auth calls, in this order, when a user signs in with a social provider.

Each function receives the results of the previous ones. The pipeline identifies the user, links the social account to
the user with the same email address or creates an inactive user, and updates the user's details. The last function
stops the sign-in of an inactive user. Smarter's own functions are in :mod:`smarter.apps.core.account.auth.pipeline`.

``associate_by_email`` trusts the email address that the provider returns. Enable only providers that verify the
addresses of their users.

See: https://python-social-auth.readthedocs.io/en/latest/pipeline.html
"""

SOCIAL_AUTH_GOOGLE_OAUTH2_KEY = (
    smarter_settings.subsystem_social_auth_google_oauth2_key.get_secret_value()
    if (
        smarter_settings.subsystem_social_auth_google_oauth2_key
        and getattr(smarter_settings.subsystem_social_auth_google_oauth2_key, "_secret_value", None) is not None
    )
    else None
)
"""
The client id of the platform at Google, from ``smarter_settings.subsystem_social_auth_google_oauth2_key``.

See: https://python-social-auth.readthedocs.io/en/latest/backends/google.html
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
The client secret of the platform at Google, from ``smarter_settings.subsystem_social_auth_google_oauth2_secret``.

It is a credential and must not be logged.
"""

SOCIAL_AUTH_GOOGLE_OAUTH2_REDIRECT_URI = urllib.parse.urljoin(
    smarter_settings.environment_url, "/social-auth/complete/google-oauth2/"
)
"""
The url to which Google returns the user after the sign-in.

Register it with Google as an authorized redirect URI.

python-social-auth doesn't read this setting. It creates the same url from its url pattern.
"""

SOCIAL_AUTH_GOOGLE_OAUTH2_SCOPE = ["openid", "email", "profile"]
"""
The permissions that Smarter requests from Google: the user's identity, email address and profile.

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
The client id of the platform at GitHub, from ``smarter_settings.subsystem_social_auth_github_key``.

See: https://python-social-auth.readthedocs.io/en/latest/backends/github.html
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
The client secret of the platform at GitHub, from ``smarter_settings.subsystem_social_auth_github_secret``.

It is a credential and must not be logged.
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
The client id of the platform at LinkedIn, from ``smarter_settings.subsystem_social_auth_linkedin_oauth2_key``.

The ``SOCIAL_AUTH_LINKEDIN_OAUTH2_*`` settings apply only to the ``linkedin-oauth2`` backend, which isn't among the
default :data:`AUTHENTICATION_BACKENDS`. LinkedIn has deprecated sign-in with its OAuth2 api. The settings exist for
installations that still use it. A new installation should use the ``linkedin-openidconnect`` backend in
:mod:`smarter.lib.social_core.backends.linkedin`, whose settings begin with ``SOCIAL_AUTH_LINKEDIN_OPENIDCONNECT``.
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
The client secret of the platform at LinkedIn, from ``smarter_settings.subsystem_social_auth_linkedin_oauth2_secret``.

It is a credential and must not be logged. See :data:`SOCIAL_AUTH_LINKEDIN_OAUTH2_KEY`.
"""

SOCIAL_AUTH_LINKEDIN_OAUTH2_SCOPE = ["openid", "profile", "email"]
"""
The permissions that Smarter requests from LinkedIn: the user's identity, profile and email address.

See :data:`SOCIAL_AUTH_LINKEDIN_OAUTH2_KEY`.
"""


SOCIAL_AUTH_LINKEDIN_OAUTH2_FIELD_SELECTORS = ["id", "first-name", "last-name", "email-address"]
"""
The fields of the user's profile to request from LinkedIn.

See :data:`SOCIAL_AUTH_LINKEDIN_OAUTH2_KEY`.
"""

SOCIAL_AUTH_LINKEDIN_OAUTH2_REDIRECT_URI = urllib.parse.urljoin(
    smarter_settings.environment_url, "/social-auth/complete/linkedin-oauth2/"
)
"""
The url to which LinkedIn returns the user after the sign-in.

Register it with LinkedIn as a redirect URL.

python-social-auth doesn't read this setting. It creates the same url from its url pattern. See
:data:`SOCIAL_AUTH_LINKEDIN_OAUTH2_KEY`.
"""

SOCIAL_AUTH_LINKEDIN_OAUTH2_EXTRA_DATA = [
    ("id", "id"),
    ("firstName", "first_name"),
    ("lastName", "last_name"),
    ("emailAddress", "email_address"),
]
"""
The fields of LinkedIn's response to store with the social account, as pairs of LinkedIn's name and the stored name.

See :data:`SOCIAL_AUTH_LINKEDIN_OAUTH2_KEY`.
"""

SOCIAL_AUTH_ADMIN_USER_SEARCH_FIELDS = ["username", "first_name", "email"]
"""
The fields of the user by which social accounts can be searched in the Django admin.

See: https://python-social-auth.readthedocs.io/en/latest/configuration/django.html
"""

LOGIN_URL = "/login/"
"""
The path of the sign-in page, to which a view that requires a signed-in user redirects.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#login-url
"""

LOGIN_REDIRECT_URL = "/"
"""
The path to which the user is redirected after signing in, unless the request names a ``next`` page.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#login-redirect-url
"""

LOGOUT_REDIRECT_URL = "/"
"""
The path to which the user is redirected after signing out.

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
The rules for new passwords, all of which Django provides with their default options.

A password must not resemble the user's name or email address, must have at least 8 characters, and must be neither a
common password nor entirely numeric.

See: https://docs.djangoproject.com/en/6.0/topics/auth/passwords/#password-validation
"""
