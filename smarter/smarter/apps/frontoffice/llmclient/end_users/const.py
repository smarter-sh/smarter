"""The constants of end user authentication: the token's header and algorithms, and the limits and timeouts."""

END_USER_TOKEN_HEADER = "X-Smarter-User-Token"
"""The HTTP header in which the chat sends the token of its user."""

SECRET_ALGORITHMS = ["HS256"]
"""The algorithms that are accepted for a token that the application signs with a shared secret."""

ISSUER_ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA"]
"""
The algorithms that are accepted for a token of an identity provider: only signatures with a public key.

HS256 is excluded, because anyone could otherwise sign a token with the provider's public key as the shared secret.
"""

MINIMUM_SECRET_LENGTH = 32
"""The minimum length of a shared secret in bytes, which is the length of an HS256 hash (RFC 7518, section 3.2)."""

MAXIMUM_SECRET_TOKEN_LIFETIME = 3600
"""
The maximum remaining lifetime, in seconds, of a token that the application signs with a shared secret.

The chat requests a new token when one expires, so a longer lifetime is unnecessary, and the limit reduces the damage of
a leaked token. It does not apply to the tokens of an identity provider, which determines their lifetime itself.
"""

CLOCK_LEEWAY = 60
"""The difference, in seconds, that is tolerated between the clocks of the token's issuer and of the platform."""

MAXIMUM_USER_ID_LENGTH = 255
"""The maximum length of the ``sub`` claim, as OpenID Connect defines it."""

SIGNING_KEYS_TIMEOUT = 3600
"""The time, in seconds, for which the public keys of an identity provider are cached."""

RENEWED_SIGNING_KEYS_TIMEOUT = 60
"""
The minimum time, in seconds, between two requests for an identity provider's keys because of an unknown key.

A provider replaces its keys from time to time, so an unknown key can be a new one. The limit prevents forged tokens
from causing a request to the provider each time.
"""

IDENTITY_PROVIDER_TIMEOUT = 5
"""The time, in seconds, to wait for a response from an identity provider."""

HASH_SALT = "smarter.apps.frontoffice.llmclient.end_users"
"""
The salt of ``end_user_key()``, which separates its hashes from the platform's other keyed hashes.

It must never change: every stored hash of a user would change with it, and users would lose access to their chat
sessions and history. The value is the name of the module that first contained it.
"""


__all__ = [
    "CLOCK_LEEWAY",
    "END_USER_TOKEN_HEADER",
    "HASH_SALT",
    "IDENTITY_PROVIDER_TIMEOUT",
    "ISSUER_ALGORITHMS",
    "MAXIMUM_SECRET_TOKEN_LIFETIME",
    "MAXIMUM_USER_ID_LENGTH",
    "MINIMUM_SECRET_LENGTH",
    "RENEWED_SIGNING_KEYS_TIMEOUT",
    "SECRET_ALGORITHMS",
    "SIGNING_KEYS_TIMEOUT",
]
