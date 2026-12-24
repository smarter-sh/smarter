"""The public keys of an identity provider, read from its OpenID Connect configuration, with which its tokens are verified."""

from http import HTTPStatus
from typing import Optional

import jwt
from cache_results import cache_results

from smarter.apps.backoffice.llmtool.plugin.safe_http import fetch
from smarter.lib.typing import SmarterDictType

from .const import (
    IDENTITY_PROVIDER_TIMEOUT,
    RENEWED_SIGNING_KEYS_TIMEOUT,
    SIGNING_KEYS_TIMEOUT,
)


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


__all__ = [
    "cached_signing_keys",
    "fetch_json_object",
    "fetch_signing_keys",
    "find_signing_key",
    "issuer_signing_key",
    "renewed_signing_keys",
]
