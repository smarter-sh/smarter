"""The constants of the end users' authentication: the header, the algorithms, the limits and the timeouts."""

END_USER_TOKEN_HEADER = "X-Smarter-User-Token"
"""The http header in which the chat sends its user's token."""

SECRET_ALGORITHMS = ["HS256"]
"""The algorithms of a token that the application signs with a shared secret."""

ISSUER_ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA"]
"""
The algorithms of an identity provider's token: public key signatures only.

A token that is signed with HS256 and the provider's public key, which anyone can read, is therefore refused.
"""

MINIMUM_SECRET_LENGTH = 32
"""The fewest bytes of a shared secret: as many as HS256's hash has (RFC 7518, section 3.2)."""

MAXIMUM_SECRET_TOKEN_LIFETIME = 3600
"""
The longest time, in seconds, that a token that the application signs may still be valid for.

The chat asks the page for a new token when one expires, so a token never needs to live longer, and one that leaks
is soon useless. An identity provider chooses its own tokens' lifetimes.
"""

CLOCK_LEEWAY = 60
"""How many seconds the application's clock may differ from the platform's."""

MAXIMUM_USER_ID_LENGTH = 255
"""The longest ``sub`` claim, as OpenID Connect defines it."""

SIGNING_KEYS_TIMEOUT = 3600
"""How long, in seconds, an identity provider's public keys are cached."""

RENEWED_SIGNING_KEYS_TIMEOUT = 60
"""
How often, in seconds, an unknown key makes the platform read an identity provider's public keys again.

A provider replaces its keys from time to time. The limit keeps made-up tokens from making the platform call it once
per request.
"""

IDENTITY_PROVIDER_TIMEOUT = 5
"""How many seconds to wait for an identity provider."""

HASH_SALT = "smarter.apps.frontoffice.llmclient.end_users"
"""
Keeps the hashes of :func:`~.keys.end_user_key` apart from the platform's other keyed hashes.

It is the name of the module that first held it, and it must never change: every stored hash of a user would change
with it, and each user's chat sessions and history would no longer be theirs.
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
