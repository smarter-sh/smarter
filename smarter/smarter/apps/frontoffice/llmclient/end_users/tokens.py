"""Verify a user's token, signed with the LLMClient's Secret or issued by its identity provider, and return its user."""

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


__all__ = ["verified_issuer_claims", "verified_secret_claims", "verify_end_user_token"]
