"""
The ``spec.config.authentication`` section of an LLMClient manifest.

It specifies how a deployed LLMClient identifies the users of the application that embeds its chat. The backend of that
application authenticates its users, and gives the chat a short-lived JSON Web Token (JWT) that identifies the user.
This section determines whether the chat requires a token, and how Smarter verifies it: with a secret that Smarter and
the application share, or with the public keys of the application's identity provider.
"""

import os
from typing import ClassVar, Literal, Optional
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator

from smarter.apps.core.manifest.models import AbstractSAMSpecBase
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.spec.config.{filename}"
"""The name of this section in the models' error messages."""

SAMLLMClientAuthenticationMode = Literal["anonymous", "optional", "required"]
"""The authentication modes: whether a chat session is anonymous, may identify its user, or must do so."""


class SAMLLMClientSpecConfigAuthentication(AbstractSAMSpecBase):
    """
    How an LLMClient identifies the people who chat with it.

    Example::

        authentication:
          mode: optional
          secret: my_chat_signing_secret

    or, with an identity provider::

        authentication:
          mode: required
          issuer: https://login.example.com/
          audience: my-application
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    mode: SAMLLMClientAuthenticationMode = Field(
        default="anonymous",
        description=(
            "How the chat treats people who are not signed in. anonymous, the default: every chat session is "
            "anonymous. optional: a session is authenticated if the page that embeds the chat says who its user is, and "
            "anonymous otherwise. required: the chat answers only users whom the page identifies. Example: optional."
        ),
    )
    secret: Optional[str] = Field(
        default=None,
        description=(
            "The name of the Secret that your application's backend signs "
            "its users' tokens with, with the HS256 algorithm. Its value is at least 32 characters. Set either secret "
            "or issuer, unless mode is anonymous. Example: my_chat_signing_secret."
        ),
    )
    issuer: Optional[str] = Field(
        default=None,
        description=(
            "The https url of the identity provider that issues your "
            "users' tokens, exactly as it is in their iss claim. Smarter reads the provider's public keys from its "
            "OpenID Connect configuration. Requires audience. Example: https://login.example.com/."
        ),
    )
    audience: Optional[str] = Field(
        default=None,
        description=(
            "The audience of your users' tokens, their aud claim, e.g. "
            "your application's client id with the identity provider. A token for anyone else is refused. Required "
            "with issuer. Example: my-application."
        ),
    )

    @field_validator("issuer")
    @classmethod
    def validate_issuer(cls, value: Optional[str]) -> Optional[str]:
        """
        Validate that the issuer is an https URL without a query string or a fragment, as OpenID Connect requires.

        :param value: The issuer.
        :returns: The issuer, unchanged, because it must equal the ``iss`` claim of the tokens. An empty one becomes
            None.
        :raises ValueError: If the issuer is not such a URL.
        """
        if not value:
            return None
        url = urlsplit(value)
        if url.scheme != "https" or not url.hostname or url.query or url.fragment:
            raise ValueError(f"authentication.issuer: {value!r} is not an https url, e.g. https://login.example.com/.")
        return value

    @model_validator(mode="after")
    def validate_verification(self) -> "SAMLLMClientSpecConfigAuthentication":
        """
        Validate that there is exactly one way to verify the users' tokens, unless every session is anonymous.

        :returns: The section, unchanged.
        :raises ValueError: If there are both a secret and an issuer, an issuer without an audience, or neither a secret
            nor an issuer although the mode requires one.
        """
        if self.secret and self.issuer:
            raise ValueError("authentication: set either secret or issuer, not both.")
        if self.issuer and not self.audience:
            # an identity provider signs tokens for many applications with the same keys.
            raise ValueError("authentication.audience is required with issuer.")
        if self.mode != "anonymous" and not self.secret and not self.issuer:
            raise ValueError(f"authentication: mode {self.mode} requires a secret or an issuer.")
        return self
