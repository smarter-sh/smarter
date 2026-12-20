"""
Who is chatting with a deployed LLMClient: the users of the application that embeds its chat.

A deployed LLMClient's chat is often part of somebody else's application, whose users have no Smarter account. The
application signs them in, and its backend gives the chat a short-lived JSON Web Token (JWT) that names the user in its
``sub`` claim. The chat sends it with each request, in the :data:`END_USER_TOKEN_HEADER` header, and
:func:`authenticate_end_user` verifies it, as the LLMClient's ``spec.config.authentication`` says:

- with a Secret that the application's backend shares with Smarter, with the HS256 algorithm, or
- with the public keys of the application's identity provider, which Smarter reads from its OpenID Connect
  configuration.

A chat session is either anonymous or one user's, never both. It is bound to its user when it starts
(:attr:`~smarter.apps.prompt.models.Prompt.end_user`), so that a session's key alone never opens an authenticated
session. Only a keyed hash of the user's id is stored, with a different value for each LLMClient. The id itself is kept
for the length of the request, and names, email addresses and other claims are ignored.

This has nothing to do with Smarter's own users and api keys, which authenticate as before.
"""

from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Any, Optional

import jwt
from cache_results import cache_results
from django.http import HttpRequest
from django.utils import timezone
from django.utils.crypto import salted_hmac

from smarter.apps.llmclient.models import LLMClient
from smarter.apps.llmtool.plugin.safe_http import SafeHttpError, fetch
from smarter.apps.prompt.contract.builders import PromptChatApiError
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])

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

HASH_SALT = "smarter.apps.llmclient.end_users"
"""Keeps the hashes of :func:`end_user_key` apart from the platform's other keyed hashes."""


class PromptChatApiUnauthorizedError(PromptChatApiError):
    """
    The LLMClient's user isn't known: their token is missing, has expired, or isn't valid.

    The chat asks the page for a new token and tries once more.
    """

    status = HTTPStatus.UNAUTHORIZED.value


@dataclass(frozen=True)
class EndUser:
    """
    The user of the application that embeds an LLMClient's chat.

    :ivar user_id: The user's id in that application, the token's ``sub`` claim. It is never stored or logged, so it is
        left out of the object's representation.
    :ivar key: The hash that stands for the user in the database: see :func:`end_user_key`.
    """

    user_id: str = field(repr=False)
    key: str


def end_user_key(llmclient_id: int, user_id: str) -> str:
    """
    Return the hash that stands for an LLMClient's user in the database.

    It is keyed with the platform's secret key, so that it can't be computed from a list of likely ids, e.g. email
    addresses, and includes the LLMClient, so that a user of two LLMClients can't be recognized as one person.

    :param llmclient_id: The LLMClient's id.
    :param user_id: The user's id in the application that embeds the chat.
    :returns: 64 hexadecimal digits.
    """
    value = f"{llmclient_id}:{user_id}"
    digest = salted_hmac(HASH_SALT, value, algorithm="sha256")
    return digest.hexdigest()


def fetch_json_object(url: str) -> SmarterDictType:
    """
    Return the JSON object at an identity provider's public https url.

    :param url: The url.
    :returns: The object.
    :raises SafeHttpError: If the url isn't public, or the request fails.
    :raises ValueError: If the response isn't a JSON object.
    """
    response = fetch(url, timeout=IDENTITY_PROVIDER_TIMEOUT)
    if response.status_code != HTTPStatus.OK:
        raise ValueError(f"the identity provider answered with status {response.status_code}")
    document = response.json()
    if not isinstance(document, dict):
        raise ValueError("the response is not a JSON object")
    return document


def fetch_signing_keys(issuer: str) -> SmarterDictType:
    """
    Return an identity provider's public keys, as a JSON Web Key Set.

    Their url is in the provider's OpenID Connect configuration, whose own url is the issuer's with a fixed path.

    :param issuer: The provider's url, the tokens' ``iss`` claim.
    :returns: The key set, e.g. ``{"keys": [{"kid": ..., "kty": "RSA", ...}]}``.
    :raises SafeHttpError: If a request fails.
    :raises ValueError: If a response isn't what OpenID Connect says.
    """
    base_url = issuer.rstrip("/")
    configuration = fetch_json_object(f"{base_url}/.well-known/openid-configuration")
    if configuration.get("issuer") != issuer:
        raise ValueError("the OpenID Connect configuration is another issuer's")
    keys_url = configuration.get("jwks_uri")
    if not isinstance(keys_url, str):
        raise ValueError("the OpenID Connect configuration has no jwks_uri")
    return fetch_json_object(keys_url)


@cache_results(timeout=SIGNING_KEYS_TIMEOUT)
def cached_signing_keys(issuer: str) -> SmarterDictType:
    """Return an identity provider's public keys, read once an hour.

    See :func:`fetch_signing_keys`.
    """
    return fetch_signing_keys(issuer)


@cache_results(timeout=RENEWED_SIGNING_KEYS_TIMEOUT)
def renewed_signing_keys(issuer: str) -> SmarterDictType:
    """Return an identity provider's public keys, read at most once a minute.

    See :func:`fetch_signing_keys`.
    """
    return fetch_signing_keys(issuer)


def find_signing_key(key_set: SmarterDictType, key_id: Optional[str]) -> Optional[jwt.PyJWK]:
    """
    Return the key of a key set that signed a token.

    :param key_set: The identity provider's JSON Web Key Set.
    :param key_id: The token's ``kid`` header, or None, which names the only key of a set of one.
    :returns: The key, or None if the set doesn't have it.
    """
    keys = []
    for item in key_set.get("keys") or []:
        if not isinstance(item, dict):
            continue
        # a key for encryption doesn't sign tokens.
        if item.get("use", "sig") == "sig":
            keys.append(item)
    if key_id is None:
        matching = keys if len(keys) == 1 else []
    else:
        matching = [item for item in keys if item.get("kid") == key_id]
    if not matching:
        return None
    return jwt.PyJWK.from_dict(matching[0])


def issuer_signing_key(issuer: str, token: str) -> jwt.PyJWK:
    """
    Return the identity provider's public key that signed a token.

    :param issuer: The provider's url.
    :param token: The token, whose header names its key.
    :returns: The key.
    :raises jwt.InvalidTokenError: If the token isn't a JWT, or the provider has no such key.
    :raises SafeHttpError: If the provider can't be reached.
    :raises ValueError: If the provider's response isn't what OpenID Connect says.
    """
    key_id = jwt.get_unverified_header(token).get("kid")
    signing_key = find_signing_key(cached_signing_keys(issuer), key_id)
    if signing_key is None:
        # the provider may have replaced its keys since they were cached.
        signing_key = find_signing_key(renewed_signing_keys(issuer), key_id)
    if signing_key is None:
        raise jwt.InvalidTokenError("the token's key is not the issuer's")
    return signing_key


def verified_secret_claims(llmclient: LLMClient, token: str) -> dict[str, Any]:
    """
    Return the claims of a token that the application signed with the LLMClient's Secret.

    :param llmclient: The LLMClient.
    :param token: The token.
    :returns: The verified claims.
    :raises ValueError: If the LLMClient's Secret is missing or too short.
    :raises jwt.PyJWTError: If the token isn't valid.
    """
    secret = llmclient.authentication_secret
    value = secret.get_secret() if secret else None
    if not value or len(value.encode()) < MINIMUM_SECRET_LENGTH:
        raise ValueError("the authentication Secret is missing or too short")
    audience = llmclient.authentication_audience or None
    claims = jwt.decode(
        token,
        key=value,
        algorithms=SECRET_ALGORITHMS,
        audience=audience,
        leeway=CLOCK_LEEWAY,
        # a token that names an audience is refused if the LLMClient doesn't.
        options={"require": ["exp", "sub"]},
    )
    # iat is not required: it is the remaining lifetime that counts.
    # exp counts the seconds since 1970, as timestamp() does.
    now = timezone.now().timestamp()
    remaining = claims["exp"] - now
    if remaining > MAXIMUM_SECRET_TOKEN_LIFETIME + CLOCK_LEEWAY:
        raise jwt.InvalidTokenError("the token is valid for too long")
    return claims


def verified_issuer_claims(llmclient: LLMClient, token: str) -> dict[str, Any]:
    """
    Return the claims of a token that the LLMClient's identity provider issued.

    :param llmclient: The LLMClient.
    :param token: The token.
    :returns: The verified claims.
    :raises ValueError: If the LLMClient has no audience, or the provider's response isn't what OpenID Connect says.
    :raises SafeHttpError: If the provider can't be reached.
    :raises jwt.PyJWTError: If the token isn't valid.
    """
    issuer = llmclient.authentication_issuer
    audience = llmclient.authentication_audience
    if not audience:
        raise ValueError("the LLMClient has an issuer without an audience")
    signing_key = issuer_signing_key(issuer, token)
    return jwt.decode(
        token,
        key=signing_key.key,
        algorithms=ISSUER_ALGORITHMS,
        audience=audience,
        issuer=issuer,
        leeway=CLOCK_LEEWAY,
        options={"require": ["exp", "sub", "iss", "aud"]},
    )


def verify_end_user_token(llmclient: LLMClient, token: str) -> EndUser:
    """
    Verify a user's token, and return its user.

    :param llmclient: The LLMClient, whose ``spec.config.authentication`` says how.
    :param token: The token.
    :returns: The user.
    :raises PromptChatApiUnauthorizedError: If the token isn't valid, or can't be verified. The log says why, without
        the token or the user's id.
    """
    try:
        if llmclient.authentication_issuer:
            claims = verified_issuer_claims(llmclient, token)
        else:
            claims = verified_secret_claims(llmclient, token)
    except jwt.ExpiredSignatureError as e:
        logger.info("LLMClient %s refused a user's token, which has expired.", llmclient.pk)
        raise PromptChatApiUnauthorizedError("Your sign-in has expired. Please sign in again.") from e
    except (jwt.PyJWTError, TypeError) as e:
        logger.warning("LLMClient %s refused a user's token: %s", llmclient.pk, type(e).__name__)
        raise PromptChatApiUnauthorizedError("Your sign-in is not valid. Please sign in again.") from e
    except (SafeHttpError, ValueError) as e:
        # the LLMClient's settings, or its identity provider, rather than the token. Nobody gets in without a
        # verified token.
        logger.error("LLMClient %s could not verify a user's token: %s", llmclient.pk, e)
        raise PromptChatApiUnauthorizedError("Your sign-in could not be verified. Please try again later.") from e
    user_id = claims["sub"]
    if not isinstance(user_id, str) or not user_id.strip() or len(user_id) > MAXIMUM_USER_ID_LENGTH:
        logger.warning("LLMClient %s refused a user's token: its sub claim is not a user id.", llmclient.pk)
        raise PromptChatApiUnauthorizedError("Your sign-in is not valid. Please sign in again.")
    return EndUser(user_id=user_id, key=end_user_key(llmclient.pk, user_id))


def authenticate_end_user(
    request: HttpRequest, llmclient: LLMClient, is_platform_request: bool = False
) -> Optional[EndUser]:
    """
    Return the user of the application that embeds the LLMClient's chat, or None for an anonymous session.

    A token that isn't valid is refused, even if the LLMClient doesn't require one: the page meant to identify its
    user, so the session must not quietly become an anonymous one.

    :param request: The configuration or prompt api's request.
    :param llmclient: The LLMClient.
    :param is_platform_request: Whether a user of Smarter itself sent the request to the platform's own api, e.g. from
        the workbench, or with the cli. They need no token.
    :returns: The user, or None.
    :raises PromptChatApiUnauthorizedError: If the token is missing and required, or isn't valid.
    """
    modes = LLMClient.AuthenticationModes
    if llmclient.authentication_mode == modes.ANONYMOUS:
        return None
    token = request.headers.get(END_USER_TOKEN_HEADER, "").strip()
    if token:
        return verify_end_user_token(llmclient, token)
    if llmclient.authentication_mode == modes.REQUIRED and not is_platform_request:
        raise PromptChatApiUnauthorizedError("Please sign in to chat.")
    return None


__all__ = [
    "END_USER_TOKEN_HEADER",
    "MINIMUM_SECRET_LENGTH",
    "EndUser",
    "PromptChatApiUnauthorizedError",
    "authenticate_end_user",
    "end_user_key",
    "verify_end_user_token",
]
