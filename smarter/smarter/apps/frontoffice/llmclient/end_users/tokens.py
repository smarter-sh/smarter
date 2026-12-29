"""
The verification of a user's token, a JSON Web Token (JWT) in whose ``sub`` claim an application identifies its user.

``spec.config.authentication`` of the LLMClient determines how a token is verified: with the public keys of an identity
provider (:func:`verified_issuer_claims`), or with a Secret that the application and Smarter share
(:func:`verified_secret_claims`). :func:`verify_end_user_token` selects the method, and converts every failure to an
error for the chat. The log does not contain tokens or user ids.
"""

from typing import Any

import jwt
from django.utils import timezone

from smarter.apps.backoffice.llmtool.end_user import EndUser
from smarter.apps.backoffice.llmtool.plugin.safe_http import SafeHttpError
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .const import (
    CLOCK_LEEWAY,
    ISSUER_ALGORITHMS,
    MAXIMUM_SECRET_TOKEN_LIFETIME,
    MAXIMUM_USER_ID_LENGTH,
    MINIMUM_SECRET_LENGTH,
    SECRET_ALGORITHMS,
)
from .errors import PromptChatApiUnauthorizedError
from .identity_provider import issuer_signing_key
from .keys import end_user_key

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])


def verified_secret_claims(llmclient: LLMClient, token: str) -> dict[str, Any]:
    """
    Verify a token that the application signed with the LLMClient's Secret, and return its claims.

    The token must expire within
    :data:`~smarter.apps.frontoffice.llmclient.end_users.const.MAXIMUM_SECRET_TOKEN_LIFETIME` seconds. If the token has
    an audience, the LLMClient must have the same one, and vice versa.

    :param llmclient: The LLMClient.
    :param token: The token.
    :returns: The claims.
    :raises ValueError: If the LLMClient's Secret is missing or too short.
    :raises jwt.PyJWTError: If the token is invalid.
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
    Verify a token that the LLMClient's identity provider issued, and return its claims.

    :param llmclient: The LLMClient.
    :param token: The token.
    :returns: The claims.
    :raises ValueError: If the LLMClient has no audience, or a response of the provider is invalid.
    :raises SafeHttpError: If a request to the provider fails.
    :raises jwt.PyJWTError: If the token is invalid.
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
    Verify a token, and return the user that it identifies.

    :param llmclient: The LLMClient, whose ``spec.config.authentication`` determines how the token is verified.
    :param token: The token.
    :returns: The user.
    :raises PromptChatApiUnauthorizedError: If the token is invalid or cannot be verified. The message is meant for the
        user of the chat, and the log contains the cause.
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


__all__ = ["verified_issuer_claims", "verified_secret_claims", "verify_end_user_token"]
