"""
The ``spec`` section of an ImageSearchPlugin manifest.

An ImageSearchPlugin gives the LLM an image search, powered by the
`Brave Image Search API <https://api-dashboard.search.brave.com/app/documentation/image-search/get-started>`__.
Its tool returns a JSON list of strings: the https urls of the images that it found.

The LLM supplies the search query, e.g. ``formula 1 race cars``, in each tool call.
``spec.imageSearchData.queryTerms``, if set, are appended to it, e.g. ``black and white
photograph``, so that Brave searches for ``formula 1 race cars black and white photograph``.
``spec.imageSearchData.searchParams`` map 1:1 to the Brave Image Search API's other query
parameters. ``spec.imageSearchData.filters`` are applied by Smarter to Brave's results, for
what the API itself cannot filter: file type, minimum size, and the websites that images
come from.

.. code-block:: yaml

    imageSearchData:
      apiKey: brave_search_api_key   # the name of a Smarter Secret
      queryTerms: null               # terms appended to every query that the LLM sends
      llmSearchParams: false         # whether the LLM may set every search parameter in each call
      searchParams:
        count: 10                    # 1 to 20
        country: us                  # a two letter country code, or all
        searchLang: en               # a language code, e.g. en, pt-br
        safesearch: strict           # strict or off
        spellcheck: true
      filters:
        fileType: jpg|png            # any of jpg, png, gif, svg, webp, avif, bmp, ico
        minWidth: 800                # pixels. Images of unknown width are skipped
        minHeight: null
        allowedDomains: []           # if not empty, only images from web pages on these domains
        blockedDomains: []           # never images on, or from web pages on, these domains
      validateUrls: true             # only return urls that respond with HTTP 200
      timeout: 10
      cacheTtl: 604800

.. note::

    **Experimental.** The ImageSearchPlugin was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental.
"""

import os
import re
from typing import Any, ClassVar, Literal, Optional

from pydantic import Field, field_validator

from smarter.apps.backoffice.llmtool.const import PluginCacheTtl
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.spec import (
    SAMPluginCommonSpec,
)
from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.policy import (
    WebsearchPolicyError,
    normalize_domains,
)
from smarter.apps.core.manifest.models import SmarterBasePydanticModel
from smarter.lib.manifest.exceptions import SAMValidationError

from .const import (
    DEFAULT_API_KEY_SECRET_NAME,
    DEFAULT_COUNT,
    DEFAULT_TIMEOUT,
    MANIFEST_KIND,
    MAX_COUNT,
    MAX_DIMENSION,
    MAX_QUERY_LENGTH,
    MAX_TIMEOUT,
)
from .enum import ImageSearchFileType, ImageSearchSafeSearch

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this part of the manifest in the messages of validation errors, e.g. ``ImageSearchPlugin.spec``."""

COUNTRY_PATTERN = re.compile(r"^([a-z]{2}|all)$")
"""Matches a two-letter country code, or ``all``."""

SEARCH_LANG_PATTERN = re.compile(r"^[a-z]{2}(-[a-z]{2,4})?$")
"""Matches a language code, e.g. ``en`` or ``pt-br``."""


def normalize_file_types(value: Any) -> Optional[str]:
    """
    Validate and normalize a ``fileType`` filter.

    :param value: File types separated by ``|``, e.g. ``jpg|png``. ``jpeg`` is read as ``jpg``.
    :returns: The normalized value, e.g. ``jpg|png``, or None if the value is empty.
    :raises ValueError: If a file type is not permitted.
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not isinstance(value, str):
        raise ValueError(f"fileType must be a string: {value}")
    permitted = ImageSearchFileType.all()
    values = [item.strip().lower() for item in value.split("|") if item.strip()]
    values = ["jpg" if item == "jpeg" else item for item in values]
    for item in values:
        if item not in permitted:
            raise ValueError(f"fileType must be any of {permitted}, separated by '|': {item}")
    return "|".join(dict.fromkeys(values)) or None


def normalize_country(value: Any) -> Optional[str]:
    """
    Validate and normalize a ``country`` search parameter.

    :param value: A two letter country code, or ``all`` for worldwide results.
    :returns: The lower case value, or None if the value is empty.
    :raises ValueError: If the value is not a two letter country code, nor ``all``.
    """
    if value is None or not str(value).strip():
        return None
    value = str(value).strip().lower()
    if not COUNTRY_PATTERN.match(value):
        raise ValueError(f"country must be a two letter country code, or all: {value}")
    return value


def normalize_search_lang(value: Any) -> Optional[str]:
    """
    Validate and normalize a ``searchLang`` search parameter.

    :param value: A language code, e.g. ``en`` or ``pt-br``.
    :returns: The lower case value, or None if the value is empty.
    :raises ValueError: If the value is not a language code.
    """
    if value is None or not str(value).strip():
        return None
    value = str(value).strip().lower()
    if not SEARCH_LANG_PATTERN.match(value):
        raise ValueError(f"searchLang must be a language code, e.g. en or pt-br: {value}")
    return value


class ImageSearchParams(SmarterBasePydanticModel):
    """
    The parameters of each request to the Brave Image Search API.

    These map 1:1 to the query parameters of the Brave Image Search API, except for ``q``, the
    query itself, which the LLM supplies. See ``imageSearchData.queryTerms``.
    """

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.searchParams"

    count: int = Field(
        default=DEFAULT_COUNT,
        ge=1,
        le=MAX_COUNT,
        description=f"The largest number of images that one search returns, from 1 to {MAX_COUNT}.",
    )
    country: Optional[str] = Field(
        default=None,
        description=(
            "The two-letter code of the country whose results are preferred, e.g. us, or all for worldwide " "results."
        ),
    )
    searchLang: Optional[str] = Field(
        default=None,
        description="Prefer images from content in this language, e.g. en or pt-br.",
    )
    safesearch: Literal[tuple(ImageSearchSafeSearch.all())] = Field(  # type: ignore[valid-type]
        default=ImageSearchSafeSearch.STRICT.value,
        description=f"Adult content filtering. One of: {ImageSearchSafeSearch.all()}",
    )
    spellcheck: bool = Field(
        default=True,
        description="Whether Brave may correct the spelling of the query.",
    )

    @field_validator("country")
    @classmethod
    def validate_country(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate the country code.

        :param v: The code, or None.
        :returns: The normalized code, or None.
        :raises SAMValidationError: If it is not valid.
        """
        try:
            return normalize_country(v)
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @field_validator("searchLang")
    @classmethod
    def validate_search_lang(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate the language code.

        :param v: The code, or None.
        :returns: The normalized code, or None.
        :raises SAMValidationError: If it is not valid.
        """
        try:
            return normalize_search_lang(v)
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @field_validator("safesearch", mode="before")
    @classmethod
    def validate_safesearch(cls, v: str) -> str:
        """
        Validate the safe search level.

        :param v: The level.
        :returns: The level, in lower case.
        :raises SAMValidationError: If there is no such level.
        """
        v = str(v).strip().lower()
        if v not in ImageSearchSafeSearch.all():
            raise SAMValidationError(
                f"{cls.class_identifier}.safesearch must be one of {ImageSearchSafeSearch.all()}: {v}"
            )
        return v


class ImageSearchFilters(SmarterBasePydanticModel):
    """
    The rules by which Smarter discards images from the search results.

    Smarter applies these to the Brave Image Search API's results.
    """

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.filters"

    fileType: Optional[str] = Field(
        default=None,
        description=(
            "Only images of these file types, separated by '|', e.g. jpg|png. " f"Any of: {ImageSearchFileType.all()}"
        ),
    )
    minWidth: Optional[int] = Field(
        default=None,
        ge=1,
        le=MAX_DIMENSION,
        description=(
            "Only images at least this many pixels wide. Images whose width " "Brave does not report are skipped."
        ),
    )
    minHeight: Optional[int] = Field(
        default=None,
        ge=1,
        le=MAX_DIMENSION,
        description=(
            "Only images at least this many pixels high. Images whose height " "Brave does not report are skipped."
        ),
    )
    allowedDomains: Optional[list[str]] = Field(
        default=None,
        description=("If not empty, only images from web pages on these domains, " "and their subdomains."),
    )
    blockedDomains: Optional[list[str]] = Field(
        default=None,
        description=("Never images on these domains, nor from web pages on them, " "including their subdomains."),
    )

    @field_validator("fileType")
    @classmethod
    def validate_file_type(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate the file types.

        :param v: The file types, or None.
        :returns: The normalized file types, or None.
        :raises SAMValidationError: If it is not valid.
        """
        try:
            return normalize_file_types(v)
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @field_validator("allowedDomains", "blockedDomains")
    @classmethod
    def validate_domains(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        """
        Validate and normalize domain names.

        :param v: The domain names, or None.
        :returns: The normalized domain names, or None.
        :raises SAMValidationError: If it is not valid.
        """
        if v is None:
            return None
        try:
            return list(normalize_domains(v))
        except WebsearchPolicyError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e


class ImageSearchData(SmarterBasePydanticModel):
    """The API key, parameters, filters and cache lifetime of an ImageSearchPlugin's searches."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    apiKey: str = Field(
        default=DEFAULT_API_KEY_SECRET_NAME,
        description=(
            "The name of the Smarter Secret that contains a Brave Search API key. "
            "The api key itself is never included in the manifest."
        ),
    )
    queryTerms: Optional[str] = Field(
        default=None,
        max_length=MAX_QUERY_LENGTH,
        description=(
            "Optional search terms appended to every query that the LLM "
            "sends, e.g. 'black and white photograph'. The LLM always supplies the query itself, e.g. 'formula 1 "
            "race cars', so that Brave searches for 'formula 1 race cars black and white photograph'."
        ),
    )
    llmSearchParams: bool = Field(
        default=False,
        description=(
            "Whether the LLM may set every Brave Image Search API "
            f"parameter in each tool call: count (up to {MAX_COUNT}), country, search_lang, safesearch and "
            "spellcheck. searchParams are then the defaults. If false, the LLM may only lower the count."
        ),
    )
    searchParams: ImageSearchParams = Field(
        default_factory=ImageSearchParams,
        description="The parameters of each request to the Brave Image Search API.",
    )
    filters: ImageSearchFilters = Field(
        default_factory=ImageSearchFilters,
        description="The rules by which Smarter discards images from the search results.",
    )
    validateUrls: bool = Field(
        default=True,
        description=(
            "Only return image urls that respond to a request with "
            "HTTP 200, and not with a web page. Urls are always https."
        ),
    )
    timeout: int = Field(
        default=DEFAULT_TIMEOUT,
        ge=1,
        le=MAX_TIMEOUT,
        description=f"The number of seconds to wait for each web request, from 1 to {MAX_TIMEOUT}.",
    )
    cacheTtl: int = Field(
        default=PluginCacheTtl.IMAGE_SEARCH,
        ge=0,
        le=PluginCacheTtl.IMAGE_SEARCH,
        description="The number of seconds for which search results are cached. 0 disables the cache.",
    )

    @field_validator("queryTerms")
    @classmethod
    def validate_query_terms(cls, v: Optional[str]) -> Optional[str]:
        """
        Normalize the query terms.

        :param v: The terms, or None.
        :returns: The terms, separated by single spaces, or None if there are none.
        """
        if v is None:
            return None
        v = " ".join(str(v).split())
        return v or None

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


class SAMImageSearchPluginSpec(SAMPluginCommonSpec):
    """The ``spec`` of an ImageSearchPlugin manifest: the plugin fields, and the settings of the image search."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    imageSearchData: ImageSearchData = Field(
        default_factory=ImageSearchData,
        description="The API key, parameters, filters and cache lifetime of the image search.",
    )
