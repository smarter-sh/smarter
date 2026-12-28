"""
The ``spec`` section of a WebsearchPlugin manifest.

A WebsearchPlugin gives the LLM access to the open web, through one tool that performs two
operations, like the web search and web fetch tools of Claude itself:

- **search** the web for a query, via a web search API, and return ranked results, each
  with a title, URL and snippet, for the LLM to cite.
- **fetch** a web page by URL, and return its main content as Markdown.

``spec.websearchData`` configures each operation. Include a ``search`` section to enable
search, and a ``fetch`` section to enable fetch. At least one is required.

.. code-block:: yaml

    websearchData:
      search:
        provider: brave            # brave or tavily
        apiKey: brave_search_key   # the name of a Smarter Secret containing the api key
        maxResults: 5
        safeSearch: moderate
        country: us
        language: en
        freshness: null            # day, week, month or year
      fetch:
        maxCharacters: 20000
        respectRobotsTxt: true
      allowedDomains: []           # if not empty, only these domains may be searched and read
      blockedDomains: []           # these domains are never searched nor read
      timeout: 15
      cacheTtl: 3600

.. note::

    **Experimental.** The WebsearchPlugin was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

import os
import re
from typing import ClassVar, Literal, Optional

from pydantic import Field, field_validator, model_validator

from smarter.apps.backoffice.llmtool.const import PluginCacheTtl
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.spec import (
    SAMPluginCommonSpec,
)
from smarter.apps.core.manifest.models import SmarterBasePydanticModel
from smarter.lib.manifest.exceptions import SAMValidationError

from .const import (
    DEFAULT_FETCH_CHARACTERS,
    DEFAULT_MAX_RESULTS,
    DEFAULT_TIMEOUT,
    MANIFEST_KIND,
    MAX_CACHE_TTL,
    MAX_FETCH_CHARACTERS,
    MAX_RESULTS,
    MAX_TIMEOUT,
    MIN_FETCH_CHARACTERS,
)
from .enum import WebsearchFreshness, WebsearchProvider, WebsearchSafeSearch
from .policy import DomainPolicy, WebsearchPolicyError, normalize_domains

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this part of the manifest in the messages of validation errors, e.g. ``WebsearchPlugin.spec``."""

COUNTRY_PATTERN = re.compile(r"^[a-z]{2}$")
"""Matches a two-letter country code, e.g. ``ca``."""

LANGUAGE_PATTERN = re.compile(r"^[a-z]{2}$")
"""Matches a two-letter language code, e.g. ``en``."""


class WebsearchSearch(SmarterBasePydanticModel):
    """The web search API that a WebsearchPlugin uses, and the parameters of its searches."""

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.search"

    provider: Literal[tuple(WebsearchProvider.all())] = Field(  # type: ignore[valid-type]
        ...,
        description=f"The web search API to use. One of: {WebsearchProvider.all()}.",
    )
    apiKey: str = Field(
        ...,
        description=(
            "The name of the Smarter Secret that contains the web search API's "
            "api key. The api key itself is never included in the manifest."
        ),
    )
    maxResults: int = Field(
        default=DEFAULT_MAX_RESULTS,
        ge=1,
        le=MAX_RESULTS,
        description=f"The maximum number of results per search, 1 to {MAX_RESULTS}.",
    )
    safeSearch: Literal[tuple(WebsearchSafeSearch.all())] = Field(  # type: ignore[valid-type]
        default=WebsearchSafeSearch.MODERATE.value,
        description=f"Adult content filtering. One of: {WebsearchSafeSearch.all()}",
    )
    country: Optional[str] = Field(
        default=None,
        description="An ISO 3166-1 alpha-2 country code, e.g. us, to localize results.",
    )
    language: Optional[str] = Field(
        default=None,
        description="The ISO 639-1 code of the language of the results, e.g. en.",
    )
    freshness: Optional[Literal[tuple(WebsearchFreshness.all())]] = Field(  # type: ignore[valid-type]
        default=None,
        description=(
            "By default, restrict results to those published within the last "
            f"{WebsearchFreshness.all()}. The LLM can override this per search."
        ),
    )

    @field_validator("provider", mode="before")
    @classmethod
    def validate_provider(cls, v: str) -> str:
        """
        Validate the provider.

        :param v: The provider's name.
        :returns: The name.
        :raises SAMValidationError: If there is no such provider.
        """
        v = str(v).strip().lower()
        if v not in WebsearchProvider.all():
            raise SAMValidationError(f"{cls.class_identifier}.provider must be one of {WebsearchProvider.all()}: {v}")
        return v

    @field_validator("apiKey")
    @classmethod
    def validate_api_key(cls, v: str) -> str:
        """
        Validate that the api key is the name of a Secret, not empty.

        :param v: The Secret's name.
        :returns: The name.
        :raises SAMValidationError: If it is empty.
        """
        if not isinstance(v, str) or not v.strip():
            raise SAMValidationError(f"{cls.class_identifier}.apiKey must be the name of a Smarter Secret.")
        return v.strip()

    @field_validator("safeSearch", mode="before")
    @classmethod
    def validate_safe_search(cls, v: str) -> str:
        """
        Validate the safe search level.

        :param v: The level.
        :returns: The level.
        :raises SAMValidationError: If there is no such level.
        """
        v = str(v).strip().lower()
        if v not in WebsearchSafeSearch.all():
            raise SAMValidationError(
                f"{cls.class_identifier}.safeSearch must be one of {WebsearchSafeSearch.all()}: {v}"
            )
        return v

    @field_validator("country")
    @classmethod
    def validate_country(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate the country code.

        :param v: The code, or None.
        :returns: The code, or None.
        :raises SAMValidationError: If it is not valid.
        """
        if v is None:
            return None
        v = str(v).strip().lower()
        if not COUNTRY_PATTERN.match(v):
            raise SAMValidationError(f"{cls.class_identifier}.country must be a two letter country code: {v}")
        return v

    @field_validator("language")
    @classmethod
    def validate_language(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate the language code.

        :param v: The code, or None.
        :returns: The code, or None.
        :raises SAMValidationError: If it is not valid.
        """
        if v is None:
            return None
        v = str(v).strip().lower()
        if not LANGUAGE_PATTERN.match(v):
            raise SAMValidationError(f"{cls.class_identifier}.language must be a two letter language code: {v}")
        return v

    @field_validator("freshness", mode="before")
    @classmethod
    def validate_freshness(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate the default freshness.

        :param v: The period, or None.
        :returns: The period, or None.
        :raises SAMValidationError: If there is no such period.
        """
        if v is None:
            return None
        v = str(v).strip().lower()
        if v not in WebsearchFreshness.all():
            raise SAMValidationError(f"{cls.class_identifier}.freshness must be one of {WebsearchFreshness.all()}: {v}")
        return v


class WebsearchFetch(SmarterBasePydanticModel):
    """The limits within which a WebsearchPlugin reads web pages."""

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.fetch"

    maxCharacters: int = Field(
        default=DEFAULT_FETCH_CHARACTERS,
        ge=MIN_FETCH_CHARACTERS,
        le=MAX_FETCH_CHARACTERS,
        description=(
            "The maximum number of characters of a web page to return, "
            f"{MIN_FETCH_CHARACTERS} to {MAX_FETCH_CHARACTERS}. Longer pages are truncated."
        ),
    )
    respectRobotsTxt: bool = Field(
        default=True,
        description="Whether to respect the robots.txt file of each website.",
    )


class WebsearchData(SmarterBasePydanticModel):
    """The operations of a WebsearchPlugin, the domains that it may reach, and its cache lifetime."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    search: Optional[WebsearchSearch] = Field(
        default=None,
        description="The settings of web searches, which require a web search API key. Omitted, the tool can't search.",
    )
    fetch: Optional[WebsearchFetch] = Field(
        default=None,
        description="The settings for reading a web page by its URL. Omitted, the tool can't read pages.",
    )
    allowedDomains: Optional[list[str]] = Field(
        default=None,
        description=("If not empty, only these domains, and their subdomains, may " "be searched and read."),
    )
    blockedDomains: Optional[list[str]] = Field(
        default=None,
        description="These domains, and their subdomains, are never searched nor read.",
    )
    timeout: int = Field(
        default=DEFAULT_TIMEOUT,
        ge=1,
        le=MAX_TIMEOUT,
        description=f"The number of seconds to wait for each web request, from 1 to {MAX_TIMEOUT}.",
    )
    cacheTtl: int = Field(
        default=PluginCacheTtl.WEBSEARCH,
        ge=0,
        le=MAX_CACHE_TTL,
        description="Seconds to cache search results and web pages. 0 disables caching.",
    )

    @field_validator("allowedDomains", "blockedDomains")
    @classmethod
    def validate_domains(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        """
        Validate and normalize domain names.

        :param v: The domain names, or None.
        :returns: The normalized domain names, or None.
        :raises SAMValidationError: If one is not valid.
        """
        if v is None:
            return None
        try:
            return list(normalize_domains(v))
        except WebsearchPolicyError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @model_validator(mode="after")
    def validate_websearch_data(self) -> "WebsearchData":
        """
        Validate that at least one operation is enabled.

        :returns: The data.
        :raises SAMValidationError: If neither searching nor reading pages is enabled.
        """
        if not self.search and not self.fetch:
            raise SAMValidationError(
                f"{self.class_identifier}: at least one of 'search' or 'fetch' is required, to enable web search or "
                "reading web pages."
            )
        return self

    @property
    def domain_policy(self) -> DomainPolicy:
        """Return the domain policy."""
        return DomainPolicy.create(allowed=self.allowedDomains, blocked=self.blockedDomains)


class SAMWebsearchPluginSpec(SAMPluginCommonSpec):
    """The ``spec`` of a WebsearchPlugin manifest: the plugin fields, and the settings of the web search."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    websearchData: WebsearchData = Field(
        ...,
        description="The searches and page reads that the tool can make, and the domains that it may reach.",
    )
