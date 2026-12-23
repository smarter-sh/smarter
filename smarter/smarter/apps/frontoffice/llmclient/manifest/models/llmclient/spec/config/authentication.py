"""
Smarter API Manifest - LLMClient.spec.config.authentication.

How a deployed LLMClient recognizes the users of the application that embeds its chat. The application's own
backend signs its users in, and gives the chat a short-lived JSON Web Token (JWT) that names the user. These
settings say whether the chat needs one, and how Smarter verifies it: with a secret that Smarter and the application
share, or with the public keys of the application's identity provider.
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

SAMLLMClientAuthenticationMode = Literal["anonymous", "optional", "required"]
"""Whether a chat session may have, or must have, a known user."""


class SAMLLMClientSpecConfigAuthentication(AbstractSAMSpecBase):
    """
    Smarter API LLMClient Manifest LLMClient.spec.config.authentication.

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
            f"{class_identifier}.mode[str]. Optional. anonymous, the default: every chat session is anonymous. "
            "optional: a session is authenticated if the page that embeds the chat says who its user is, and "
            "anonymous otherwise. required: the chat answers only users whom the page identifies. Example: optional."
        ),
    )
    secret: Optional[str] = Field(
        default=None,
        description=(
            f"{class_identifier}.secret[str]. Optional. The name of the Secret that your application's backend signs "
            "its users' tokens with, with the HS256 algorithm. Its value is at least 32 characters. Set either secret "
            "or issuer, unless mode is anonymous. Example: my_chat_signing_secret."
        ),
    )
    issuer: Optional[str] = Field(
        default=None,
        description=(
            f"{class_identifier}.issuer[str]. Optional. The https url of the identity provider that issues your "
            "users' tokens, exactly as it is in their iss claim. Smarter reads the provider's public keys from its "
            "OpenID Connect configuration. Requires audience. Example: https://login.example.com/."
        ),
    )
    audience: Optional[str] = Field(
        default=None,
        description=(
            f"{class_identifier}.audience[str]. Optional. The audience of your users' tokens, their aud claim, e.g. "
            "your application's client id with the identity provider. A token for anyone else is refused. Required "
            "with issuer. Example: my-application."
        ),
    )

    @field_validator("issuer")
    @classmethod
    def validate_issuer(cls, value: Optional[str]) -> Optional[str]:
        """
        Require an https url, without a query string or a fragment, as OpenID Connect does.

        :param value: The issuer.
        :returns: The issuer, unchanged, because it must equal the tokens' ``iss`` claim.
        :raises ValueError: If it is anything else.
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
        Require exactly one way to verify the users' tokens, unless every session is anonymous.

        :raises ValueError: If there is none, if there are two, or if an issuer has no audience.
        """
        if self.secret and self.issuer:
            raise ValueError("authentication: set either secret or issuer, not both.")
        if self.issuer and not self.audience:
            # an identity provider signs tokens for many applications with the same keys.
            raise ValueError("authentication.audience is required with issuer.")
        if self.mode != "anonymous" and not self.secret and not self.issuer:
            raise ValueError(f"authentication: mode {self.mode} requires a secret or an issuer.")
        return self
