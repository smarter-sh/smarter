"""
Smarter API Manifest - Proxy.spec.

A Proxy forwards requests, as they are, to an LLM provider's native API, and adds the
provider's API key, which Smarter keeps in a Secret. Callers authenticate with a Smarter
API key instead, and so never see the provider's.

.. code-block:: yaml

    spec:
      provider: anthropic                 # the name of a Provider
      apiKey: anthropic_api_key           # the name of a Secret. Optional: defaults to the Provider's.
      baseUrl: https://api.anthropic.com/v1/   # Optional: defaults to the Provider's.
      auth:
        header: x-api-key                 # where the provider expects its API key
        scheme: ""                        # its prefix, e.g. Bearer. Empty for none.
      headers:
        anthropic-version: "2023-06-01"   # added to every request
      allowedPaths:                       # glob patterns. Empty allows every path.
        - messages
        - messages/count_tokens
        - models
        - models/*
      timeout: 120                        # seconds
      isActive: true
      journalBodies: true                 # journal the prompts and completions
      guardrails:                         # the names of Guardrails. Optional.
        - pii_redaction_input

A request to ``/api/v1/proxy/<name>/messages`` is forwarded to
``https://api.anthropic.com/v1/messages``, after its input guardrails screened the caller's message. Its output
guardrails screen the answer before it is returned.
"""

import os
import re
from typing import ClassVar, List, Optional
from urllib.parse import urlparse

from pydantic import ConfigDict, Field, field_validator

from smarter.apps.backoffice.proxy.const import (
    DEFAULT_AUTH_HEADER,
    DEFAULT_AUTH_SCHEME,
    DEFAULT_TIMEOUT,
    HOP_BY_HOP_HEADERS,
    MAX_TIMEOUT,
    RESERVED_HEADERS,
)
from smarter.apps.backoffice.proxy.manifest.models.proxy.const import MANIFEST_KIND
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.manifest.models import (
    AbstractSAMOwnedSpecBase,
    AbstractSAMSpecBase,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"

HEADER_NAME = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")
"""An HTTP header name: an RFC 9110 token."""
RESOURCE_NAME = re.compile(r"^[A-Za-z0-9_\-]+$")
"""The name of a Provider or Secret."""
PATH_PATTERN = re.compile(r"^[A-Za-z0-9_\-.:/*?\[\]{}]+$")


class ProxyBaseModel(AbstractSAMSpecBase):
    """Base class of the Proxy spec's blocks.

    Unknown fields are rejected, to catch typos.
    """

    model_config = ConfigDict(extra="forbid")


def validate_header_name(name: str, field: str) -> str:
    """
    Strip an HTTP header name, and check that it is one.

    :param name: The header name.
    :param field: The manifest field, for the error message.
    :returns: The stripped name.
    :raises SAMValidationError: when it is not a valid HTTP header name.
    """
    name = str(name).strip()
    if not HEADER_NAME.match(name):
        raise SAMValidationError(f"{field}: '{name}' is not a valid HTTP header name.")
    return name


def validate_header_value(value: str, field: str) -> str:
    """
    Check that an HTTP header value has no line breaks, which would allow header injection.

    :param value: The header value.
    :param field: The manifest field, for the error message.
    :returns: The value, as a string.
    :raises SAMValidationError: when it contains a carriage return or line feed.
    """
    value = str(value)
    if "\r" in value or "\n" in value:
        raise SAMValidationError(f"{field}: header values may not contain line breaks.")
    return value


class SAMProxySpecAuth(ProxyBaseModel):
    """Spec.auth: how the provider expects its API key."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".auth"

    header: str = Field(
        default=DEFAULT_AUTH_HEADER,
        description=(
            f"{class_identifier}.header[str]: the HTTP header in which the provider expects its API key, "
            "e.g. Authorization (OpenAI), x-api-key (Anthropic) or x-goog-api-key (Google Gemini)."
        ),
    )
    scheme: Optional[str] = Field(
        default=DEFAULT_AUTH_SCHEME,
        description=(
            f"{class_identifier}.scheme[str]: the prefix of the API key in the header, e.g. Bearer. "
            "Empty or null for none, e.g. for x-api-key."
        ),
    )

    @field_validator("header")
    @classmethod
    def validate_header(cls, v: str) -> str:
        """
        Check that ``auth.header`` is a header name that can carry an API key.

        Hop-by-hop headers, ``Host``, ``Content-Length``, ``Content-Type`` and ``Cookie`` cannot.

        :param v: The header name.
        :returns: The stripped header name.
        :raises SAMValidationError: when it is not a valid header name, or cannot carry an API key.
        """
        v = validate_header_name(v, "auth.header")
        if v.lower() in HOP_BY_HOP_HEADERS or v.lower() in ("host", "content-length", "content-type", "cookie"):
            raise SAMValidationError(f"auth.header: '{v}' cannot carry an API key.")
        return v

    @field_validator("scheme")
    @classmethod
    def validate_scheme(cls, v: Optional[str]) -> str:
        """
        Normalize ``auth.scheme`` to a single word, or an empty string for none.

        :param v: The scheme, e.g. ``Bearer``, or None.
        :returns: The stripped scheme, or an empty string.
        :raises SAMValidationError: when it is not a single word.
        """
        v = str(v or "").strip()
        if v and not HEADER_NAME.match(v):
            raise SAMValidationError(f"auth.scheme: '{v}' must be a single word, e.g. Bearer, or empty.")
        return v


class SAMProxySpec(ProxyBaseModel, AbstractSAMOwnedSpecBase):
    """Smarter API Proxy Manifest Proxy.spec."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    provider: str = Field(
        ...,
        description=(
            f"{class_identifier}.provider[str]: the name of the Provider whose API the {MANIFEST_KIND} forwards "
            "to, e.g. openai. It must belong to, or be shared with, the manifest's owner."
        ),
    )
    apiKey: Optional[str] = Field(
        default=None,
        description=(
            f"{class_identifier}.apiKey[str]: the name of the Secret that contains the provider's API key. It "
            "must belong to, or be shared with, the manifest's owner. Defaults to the Provider's API key."
        ),
    )
    baseUrl: Optional[str] = Field(
        default=None,
        description=(
            f"{class_identifier}.baseUrl[str]: the base URL of the provider's API, e.g. https://api.openai.com/v1/. "
            "Defaults to the Provider's base URL."
        ),
    )
    auth: SAMProxySpecAuth = Field(
        default_factory=SAMProxySpecAuth,
        description=f"{class_identifier}.auth[object]: how the provider expects its API key. Defaults to Authorization: Bearer.",
    )
    headers: dict[str, str] = Field(
        default_factory=dict,
        description=(
            f"{class_identifier}.headers[dict]: other HTTP headers that are added to every request, e.g. "
            "anthropic-version. They replace the caller's headers of the same name."
        ),
    )
    allowedPaths: list[str] = Field(
        default_factory=list,
        description=(
            f"{class_identifier}.allowedPaths[list]: glob patterns of the paths, relative to baseUrl, that callers "
            "may use, e.g. chat/completions or models/*. Empty allows every path."
        ),
    )
    timeout: int = Field(
        default=DEFAULT_TIMEOUT,
        ge=1,
        le=MAX_TIMEOUT,
        description=f"{class_identifier}.timeout[int]: the most seconds to wait for the provider's response.",
    )
    isActive: bool = Field(
        default=True,
        description=f"{class_identifier}.isActive[bool]: inactive {MANIFEST_KIND} refuse every request.",
    )
    journalBodies: bool = Field(
        default=True,
        description=(
            f"{class_identifier}.journalBodies[bool]: whether the journal entry of each forwarded request keeps "
            "the request's and the response's bodies, i.e. the prompts and the completions, with their credentials "
            "redacted. Set it to false to keep only the method, path, status and token usage."
        ),
    )
    customDomain: Optional[str] = Field(
        default=None,
        description=(
            f"{class_identifier}.customDomain[str]: the name of a CustomDomain of the owner's account, e.g. "
            "llm_example_com, on which the Proxy is also served once the domain is verified, at "
            "https://<name>.<domain>/, e.g. https://openai.llm.example.com/, whose root is the provider's base URL. "
            "Several Proxies may share a domain. Leave it out to serve the Proxy only at /api/v1/proxy/<name>/."
        ),
    )

    guardrails: Optional[List[str]] = Field(
        default=None,
        description=(
            f"{class_identifier}.guardrails[list]. Optional. The names of the Guardrails that screen the requests "
            f"that the {MANIFEST_KIND} relays, and the provider's answers. Example: ['pii_redaction_input']. Each "
            "must be a Guardrail that you own, or that is shared with you, such as Smarter's built-in guardrails. "
            "Input guardrails run on the caller's latest message before it is sent to the provider: a block is "
            "refused, in the provider API's own error format, and never reaches the provider. Output guardrails run "
            "on the answer before it is returned, streamed or not: a streamed answer is then read whole before any "
            "of it is returned. Only the conversation APIs are screened: chat/completions, completions, responses, "
            "messages and Gemini's generateContent."
        ),
    )

    @field_validator("provider")
    @classmethod
    def validate_provider(cls, v: str) -> str:
        """
        Strip ``provider``, and check that it is a valid Provider name.

        :param v: The Provider's name.
        :returns: The stripped name.
        :raises SAMValidationError: when it is not a valid name.
        """
        v = str(v or "").strip()
        if not RESOURCE_NAME.match(v):
            raise SAMValidationError(f"provider: '{v}' is not a valid Provider name.")
        return v

    @field_validator("apiKey")
    @classmethod
    def validate_api_key(cls, v: Optional[str]) -> Optional[str]:
        """
        Strip ``apiKey``, and check that it is a Secret's name rather than a key.

        :param v: The Secret's name, or None for the Provider's API key.
        :returns: The stripped name, or None.
        :raises SAMValidationError: when it is not a valid Secret name.
        """
        if v is None:
            return None
        v = str(v).strip()
        if not RESOURCE_NAME.match(v):
            raise SAMValidationError(
                f"apiKey: '{v}' is not a valid Secret name. It is the name of a Secret, not the API key itself."
            )
        return v

    @field_validator("guardrails")
    @classmethod
    def validate_guardrails(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        """
        Strip the names of ``guardrails``, check them, and drop duplicates.

        :param v: The Guardrails' names, or None.
        :returns: The stripped, unique names, in order, or None when there are none.
        :raises SAMValidationError: when a name is not a valid Guardrail name.
        """
        if not v:
            return None
        retval: List[str] = []
        for name in v:
            name = str(name or "").strip()
            if not RESOURCE_NAME.match(name):
                raise SAMValidationError(f"guardrails: '{name}' is not a valid Guardrail name.")
            if name not in retval:
                retval.append(name)
        return retval

    @field_validator("customDomain")
    @classmethod
    def validate_custom_domain(cls, v: Optional[str]) -> Optional[str]:
        """
        Strip ``customDomain``, and check that it is a CustomDomain's name rather than a domain name.

        :param v: The CustomDomain's name, or None for none.
        :returns: The stripped name, or None when it is None or blank.
        :raises SAMValidationError: when it is not a valid CustomDomain name.
        """
        if v is None or not str(v).strip():
            return None
        v = str(v).strip()
        if not RESOURCE_NAME.match(v):
            raise SAMValidationError(
                f"customDomain: '{v}' is not a valid CustomDomain name. It is the name of a CustomDomain, e.g. "
                "llm_example_com, not the domain name itself."
            )
        return v

    @field_validator("baseUrl")
    @classmethod
    def validate_base_url(cls, v: Optional[str]) -> Optional[str]:
        """
        Check that ``baseUrl`` is a plain http(s) URL, and give it a trailing slash.

        :param v: The URL, or None.
        :returns: The URL with a trailing slash, or None when it is None or blank.
        :raises SAMValidationError: when it is not http(s), has no host, or contains credentials, a query
            or a fragment.
        """
        if v is None or not str(v).strip():
            return None
        v = str(v).strip()
        url = urlparse(v)
        if url.scheme not in ("http", "https") or not url.hostname:
            raise SAMValidationError(f"baseUrl: '{v}' must be an http(s) URL.")
        if url.username or url.password:
            raise SAMValidationError("baseUrl: may not contain credentials. Use apiKey.")
        if url.query or url.fragment:
            raise SAMValidationError(f"baseUrl: '{v}' may not contain a query or fragment.")
        return v if v.endswith("/") else v + "/"

    @field_validator("headers")
    @classmethod
    def validate_headers(cls, v: dict[str, str]) -> dict[str, str]:
        """
        Check the names and values of ``headers``, and reject reserved names.

        :param v: The headers, by name.
        :returns: The headers, with stripped names.
        :raises SAMValidationError: when a name is invalid or reserved, or a value has a line break.
        """
        retval = {}
        for name, value in (v or {}).items():
            name = validate_header_name(name, "headers")
            if name.lower() in RESERVED_HEADERS:
                raise SAMValidationError(
                    f"headers: '{name}' is reserved. Use auth for the provider's API key, which Smarter adds."
                )
            retval[name] = validate_header_value(value, f"headers.{name}")
        return retval

    @field_validator("allowedPaths")
    @classmethod
    def validate_allowed_paths(cls, v: list[str]) -> list[str]:
        """
        Normalize ``allowedPaths``, stripping whitespace and slashes, and reject invalid patterns.

        :param v: The glob patterns.
        :returns: The normalized patterns.
        :raises SAMValidationError: when a pattern is empty, has invalid characters, contains ``://``, or
            has an empty, ``.`` or ``..`` segment.
        """
        retval = []
        for pattern in v or []:
            pattern = str(pattern).strip().strip("/")
            segments = pattern.split("/")
            if (
                not pattern
                or not PATH_PATTERN.match(pattern)
                or "://" in pattern
                or any(segment in ("", ".", "..") for segment in segments)
            ):
                raise SAMValidationError(
                    f"allowedPaths: '{pattern}' is not a path pattern, e.g. chat/completions or models/*."
                )
            retval.append(pattern)
        return retval


__all__ = [
    "SAMProxySpec",
    "SAMProxySpecAuth",
]
