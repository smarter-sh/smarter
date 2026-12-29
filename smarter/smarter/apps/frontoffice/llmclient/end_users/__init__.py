"""
The authentication of end users: the users of the application in which an LLMClient's chat is embedded.

These users have no Smarter account. The application signs them in, and its backend gives the chat a short-lived JSON
Web Token (JWT), whose ``sub`` claim contains the user's id. The chat sends the token in the
:data:`END_USER_TOKEN_HEADER` header of each request, and :func:`authenticate_end_user` verifies it as the LLMClient's
``spec.config.authentication`` specifies:

- with a Secret that the application's backend shares with Smarter, and the HS256 algorithm, or
- with the public keys of the application's identity provider, which Smarter finds through the provider's OpenID Connect
  configuration.

The authentication of Smarter's own users and API keys is separate.

**Rules**

- A chat session is either anonymous or belongs to one user. It is bound to the user when it starts
  (:attr:`~smarter.apps.backoffice.prompt.models.Prompt.end_user`), so that a session key alone does not give access to
  an authenticated session.
- Only a keyed hash of the user's id is stored, and it is different for each LLMClient. The id itself is kept for the
  duration of the request, for the tools that need it (:mod:`smarter.apps.backoffice.llmtool.end_user`). Names, email
  addresses and other claims are ignored.

**Modules**

- :mod:`~smarter.apps.frontoffice.llmclient.end_users.authentication`: finds the user of a chat request.
- :mod:`~smarter.apps.frontoffice.llmclient.end_users.tokens`: verifies a token.
- :mod:`~smarter.apps.frontoffice.llmclient.end_users.identity_provider`: requests and caches the public keys of an
  identity provider.
- :mod:`~smarter.apps.frontoffice.llmclient.end_users.keys`: computes the hash that identifies a user.
- :mod:`~smarter.apps.frontoffice.llmclient.end_users.errors`: the error for a user who cannot be authenticated.
- :mod:`~smarter.apps.frontoffice.llmclient.end_users.const`: the header, the algorithms, the limits and the timeouts.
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
