"""
The public keys of an identity provider, with which the tokens that it issues are verified.

A provider publishes its keys at a URL that its OpenID Connect configuration contains. :func:`issuer_signing_key` finds
the key of a token. The keys are cached for
:data:`~smarter.apps.frontoffice.llmclient.end_users.const.SIGNING_KEYS_TIMEOUT` seconds, and are requested again when a
token was signed with an unknown key.

An LLMClient's manifest contains the URL of its provider, so the requests are made with
:func:`~smarter.apps.backoffice.llmtool.plugin.safe_http.fetch`, which only connects to public addresses.
"""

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
    Request a public URL of an identity provider, and return the JSON object of the response.

    :param url: The URL.
    :returns: The parsed object.
    :raises SafeHttpError: If the URL is not public, or the request fails.
    :raises ValueError: If the status is not 200, or the response is not a JSON object.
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
    Request the public keys of an identity provider, as a JSON Web Key Set.

    The URL of the keys is in the provider's OpenID Connect configuration, which is at a fixed path below the issuer's
    URL.

    :param issuer: The provider's URL, which is the ``iss`` claim of its tokens.
    :returns: The key set, e.g. ``{"keys": [{"kid": ..., "kty": "RSA", ...}]}``.
    :raises SafeHttpError: If a request fails.
    :raises ValueError: If a response is invalid, or the configuration is that of another issuer.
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
    """
    Return the public keys of an identity provider, from the cache if possible.

    :param issuer: The provider's URL.
    :returns: The key set. See :func:`fetch_signing_keys`, which also describes the exceptions.
    """
    return fetch_signing_keys(issuer)


@cache_results(timeout=RENEWED_SIGNING_KEYS_TIMEOUT)
def renewed_signing_keys(issuer: str) -> SmarterDictType:
    """
    Return the public keys of an identity provider, at most a minute old, to find a key that is not cached yet.

    :param issuer: The provider's URL.
    :returns: The key set. See :func:`fetch_signing_keys`, which also describes the exceptions.
    """
    return fetch_signing_keys(issuer)


def find_signing_key(key_set: SmarterDictType, key_id: Optional[str]) -> Optional[jwt.PyJWK]:
    """
    Return the key with a given id from a key set.

    Keys that are not for signatures are ignored.

    :param key_set: The JSON Web Key Set of the identity provider.
    :param key_id: The ``kid`` header of the token. If it is None, the key set must contain exactly one signing key.
    :returns: The key, or None if the set does not contain it.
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
    Return the public key with which an identity provider signed a token.

    :param issuer: The provider's URL.
    :param token: The token, whose ``kid`` header identifies the key.
    :returns: The key.
    :raises jwt.InvalidTokenError: If the token is malformed, or the provider has no such key.
    :raises SafeHttpError: If a request to the provider fails.
    :raises ValueError: If a response of the provider is invalid.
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
