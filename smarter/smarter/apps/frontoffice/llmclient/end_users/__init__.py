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
(:attr:`~smarter.apps.backoffice.prompt.models.Prompt.end_user`), so that a session's key alone never opens an authenticated
session. Only a keyed hash of the user's id is stored, with a different value for each LLMClient. The id itself is kept
for the length of the request, for the tools that need it (:mod:`smarter.apps.backoffice.llmtool.end_user`), and names, email
addresses and other claims are ignored.

This has nothing to do with Smarter's own users and api keys, which authenticate as before.

The package's modules:

- :mod:`~smarter.apps.frontoffice.llmclient.end_users.const`: the header, the algorithms, the limits and the timeouts.
- :mod:`~smarter.apps.frontoffice.llmclient.end_users.errors`: the error of a request whose user isn't known.
- :mod:`~smarter.apps.frontoffice.llmclient.end_users.keys`: the hash that stands for a user.
- :mod:`~smarter.apps.frontoffice.llmclient.end_users.identity_provider`: an identity provider's public keys.
- :mod:`~smarter.apps.frontoffice.llmclient.end_users.tokens`: the verification of a user's token.
- :mod:`~smarter.apps.frontoffice.llmclient.end_users.authentication`: the user of a chat request, or None.
"""

from smarter.apps.backoffice.llmtool.end_user import EndUser

from .authentication import authenticate_end_user
from .const import (
    END_USER_TOKEN_HEADER,
    IDENTITY_PROVIDER_TIMEOUT,
    MINIMUM_SECRET_LENGTH,
)
from .errors import PromptChatApiUnauthorizedError
from .identity_provider import find_signing_key
from .keys import end_user_key
from .tokens import verify_end_user_token

__all__ = [
    "END_USER_TOKEN_HEADER",
    "IDENTITY_PROVIDER_TIMEOUT",
    "MINIMUM_SECRET_LENGTH",
    "EndUser",
    "PromptChatApiUnauthorizedError",
    "authenticate_end_user",
    "end_user_key",
    "find_signing_key",
    "verify_end_user_token",
]
