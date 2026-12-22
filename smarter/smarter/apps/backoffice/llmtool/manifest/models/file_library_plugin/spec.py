"""
Smarter API Manifest - FileLibraryPlugin.spec.

A FileLibraryPlugin shows the LLM's readers files from storage that the operator keeps: images, slides, handouts,
documents. Smarter never copies the files. It lists them, chooses some by the manifest's ``selection`` rule, and gives
the LLM a link to Smarter for each one, which records the open, then redirects to a url that works for a few minutes
(ADR-040).

The source is one of two:

- ``s3``, an S3 bucket in the operator's account, which Smarter reads by assuming an IAM role there. The role's trust
  policy names the external id that Smarter generates for the plugin, which ``describe`` shows in the status. A
  CloudFront distribution in front of the bucket, if any, serves the files instead, with urls that the operator's
  own private key signs.
- ``platform``, a folder under ``stackademy/`` of the platform's own bucket, which Smarter reads with its own
  credentials. Every platform's Stackademy example plugins use it, so they need no bucket or role of their own.

.. code-block:: yaml

    fileLibraryData:
      source:
        s3:
          bucket: acme-training            # the bucket's name
          region: us-east-1                # the bucket's region
          prefix: slides/                  # only files under this folder, or empty for the whole bucket
          roleArn: arn:aws:iam::123456789012:role/smarter-file-library
          cloudfront:                      # optional
            domain: files.example.com      # the distribution's domain
            keyPairId: K2JCJMDEHXQW5F      # the id of its public key
            privateKey: cloudfront_key     # the name of the Smarter Secret that holds the private key
      # or, instead of s3:
      #   platform:
      #     prefix: stackademy/syllabi/    # a folder under stackademy/ of the platform's own bucket
      selection: leastShown                # random, newest, oldest, mostShown, leastShown, recentlyOpened, mostOpened
      filters:
        extensions: [pdf, pptx, png]       # only files with these extensions
        contentTypes: [image/*]            # only files of these types, e.g. image/png or image/*
      limit: 5                             # the most files that one tool call returns, 1 to 20
      cacheTtl: 3600                       # seconds to cache the listing of the files
"""

import mimetypes
import os
import re
from typing import Any, ClassVar, Literal, Optional

from pydantic import Field, field_validator, model_validator

from smarter.apps.backoffice.llmtool.const import PluginCacheTtl
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.spec import (
    SAMPluginCommonSpec,
)
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.manifest.models import SmarterBasePydanticModel

from .const import (
    DEFAULT_LIMIT,
    MANIFEST_KIND,
    MAX_FILTER_ITEMS,
    MAX_LIMIT,
    MAX_PREFIX_LENGTH,
    PLATFORM_FILES_PREFIX,
)
from .enum import FileLibrarySelection, FileLibrarySourceType

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"

BUCKET_PATTERN = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
"""An S3 bucket's name: 3 to 63 lower case letters, digits, dots and hyphens, starting and ending with a letter or digit."""
REGION_PATTERN = re.compile(r"^[a-z]{2}(-[a-z]+)+-\d$")
"""An AWS region, e.g. ``us-east-1`` or ``ca-central-1``."""
ROLE_ARN_PATTERN = re.compile(r"^arn:aws(-[a-z]+)*:iam::\d{12}:role/[\w+=,.@/-]{1,512}$")
"""An IAM role's ARN, e.g. ``arn:aws:iam::123456789012:role/smarter-file-library``."""
DOMAIN_PATTERN = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
"""A domain name, e.g. ``files.example.com`` or ``d111111abcdef8.cloudfront.net``."""
KEY_PAIR_ID_PATTERN = re.compile(r"^[A-Z0-9]{8,64}$")
"""The id of a CloudFront public key, e.g. ``K2JCJMDEHXQW5F``."""
EXTENSION_PATTERN = re.compile(r"^[a-z0-9]{1,16}$")
"""A file extension, without its dot, e.g. ``pdf``."""
CONTENT_TYPE_PATTERN = re.compile(r"^[a-z]+/([a-z0-9][a-z0-9.+-]*|\*)$")
"""A content type, e.g. ``image/png``, or every type of a family, e.g. ``image/*``."""


def matches_pattern(value: Any, pattern: re.Pattern, what: str, lower: bool = True) -> str:
    """
    Return a value, stripped and in lower case, if it matches a pattern.

    :param value: The value.
    :param pattern: The pattern that it must match.
    :param what: What the value is, for the error, e.g. ``bucket``.
    :param lower: Whether to put the value in lower case first.
    :returns: The normalized value.
    :raises ValueError: If the value isn't a string, or doesn't match.
    """
    if not isinstance(value, str):
        raise ValueError(f"{what} must be a string: {value}")
    normalized = value.strip()
    if lower:
        normalized = normalized.lower()
    if not pattern.match(normalized):
        raise ValueError(f"{what} is not valid: {value}")
    return normalized


def normalize_prefix(value: Any) -> str:
    """
    Validate and normalize a folder prefix.

    :param value: The start of the keys, e.g. ``slides/``. A leading slash is removed, since S3's keys have none.
    :returns: The prefix, or an empty string for the whole bucket.
    :raises ValueError: If the prefix is too long, or isn't a string.
    """
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"prefix must be a string: {value}")
    prefix = value.strip().lstrip("/")
    if len(prefix) > MAX_PREFIX_LENGTH:
        raise ValueError(f"prefix may have at most {MAX_PREFIX_LENGTH} characters.")
    return prefix


def normalize_extensions(value: Any) -> list[str]:
    """
    Validate and normalize the ``extensions`` filter.

    :param value: File extensions, e.g. ``["pdf", ".PNG"]``. A leading dot is removed.
    :returns: The extensions, in lower case, without duplicates.
    :raises ValueError: If an extension isn't valid, or there are too many.
    """
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"extensions must be a list: {value}")
    if len(value) > MAX_FILTER_ITEMS:
        raise ValueError(f"extensions may list at most {MAX_FILTER_ITEMS} extensions.")
    extensions = []
    for item in value:
        without_dot = item.lstrip(".") if isinstance(item, str) else item
        extension = matches_pattern(without_dot, EXTENSION_PATTERN, "an extension")
        extensions.append(extension)
    unique = list(dict.fromkeys(extensions))
    return unique


def normalize_content_types(value: Any) -> list[str]:
    """
    Validate and normalize the ``contentTypes`` filter.

    :param value: Content types, e.g. ``["image/*", "application/pdf"]``.
    :returns: The content types, in lower case, without duplicates.
    :raises ValueError: If a content type isn't valid, or there are too many.
    """
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"contentTypes must be a list: {value}")
    if len(value) > MAX_FILTER_ITEMS:
        raise ValueError(f"contentTypes may list at most {MAX_FILTER_ITEMS} content types.")
    content_types = []
    for item in value:
        content_type = matches_pattern(item, CONTENT_TYPE_PATTERN, "a content type")
        content_types.append(content_type)
    unique = list(dict.fromkeys(content_types))
    return unique


def content_type_of(key: str) -> str:
    """
    Return the content type of a file, from its extension.

    :param key: The file's key, e.g. ``slides/week-1.pdf``.
    :returns: Its content type, e.g. ``application/pdf``, or ``application/octet-stream`` if the extension is unknown.
    """
    guessed, _ = mimetypes.guess_type(key, strict=False)
    if guessed is None:
        return "application/octet-stream"
    return guessed


class FileLibraryCloudFront(SmarterBasePydanticModel):
    """Smarter API - FileLibraryPlugin.spec.fileLibraryData.source.s3.cloudfront."""

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.source.s3.cloudfront"

    domain: str = Field(
        ...,
        description=f"{class_identifier}.domain[str]: the distribution's domain, e.g. files.example.com.",
    )
    keyPairId: str = Field(
        ...,
        description=(
            f"{class_identifier}.keyPairId[str]: the id of the public key, in the distribution's key group, that "
            "verifies the urls that Smarter signs, e.g. K2JCJMDEHXQW5F."
        ),
    )
    privateKey: str = Field(
        ...,
        description=(
            f"{class_identifier}.privateKey[str]: the name of the Smarter Secret that holds the matching RSA private "
            "key, in PEM format. The key itself is never included in the manifest."
        ),
    )

    @field_validator("domain")
    @classmethod
    def validate_domain(cls, v: str) -> str:
        """Validate the distribution's domain."""
        try:
            return matches_pattern(v, DOMAIN_PATTERN, "domain")
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @field_validator("keyPairId")
    @classmethod
    def validate_key_pair_id(cls, v: str) -> str:
        """Validate the public key's id."""
        try:
            return matches_pattern(v, KEY_PAIR_ID_PATTERN, "keyPairId", lower=False)
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @field_validator("privateKey")
    @classmethod
    def validate_private_key(cls, v: str) -> str:
        """Validate that the private key is the name of a Secret, not empty."""
        if not isinstance(v, str) or not v.strip():
            raise SAMValidationError(f"{cls.class_identifier}.privateKey must be the name of a Smarter Secret.")
        if "BEGIN" in v:
            raise SAMValidationError(
                f"{cls.class_identifier}.privateKey must be the name of a Smarter Secret, never the key itself."
            )
        return v.strip()


class FileLibraryS3Source(SmarterBasePydanticModel):
    """Smarter API - FileLibraryPlugin.spec.fileLibraryData.source.s3."""

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.source.s3"

    bucket: str = Field(..., description=f"{class_identifier}.bucket[str]: the bucket's name.")
    region: str = Field(..., description=f"{class_identifier}.region[str]: the bucket's region, e.g. us-east-1.")
    prefix: str = Field(
        default="",
        description=(
            f"{class_identifier}.prefix[str]: only files under this folder, e.g. slides/, or empty for the whole "
            "bucket."
        ),
    )
    roleArn: str = Field(
        ...,
        description=(
            f"{class_identifier}.roleArn[str]: the ARN of the IAM role in your account that Smarter assumes to read "
            "the bucket. Its trust policy requires the externalId in the plugin's status."
        ),
    )
    cloudfront: Optional[FileLibraryCloudFront] = Field(
        default=None,
        description=(
            f"{class_identifier}.cloudfront[obj]: optional, a CloudFront distribution in front of the bucket, which "
            "serves the files instead."
        ),
    )

    @field_validator("bucket")
    @classmethod
    def validate_bucket(cls, v: str) -> str:
        """Validate the bucket's name."""
        try:
            return matches_pattern(v, BUCKET_PATTERN, "bucket")
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @field_validator("region")
    @classmethod
    def validate_region(cls, v: str) -> str:
        """Validate the bucket's region."""
        try:
            return matches_pattern(v, REGION_PATTERN, "region")
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @field_validator("prefix", mode="before")
    @classmethod
    def validate_prefix(cls, v: Any) -> str:
        """Validate and normalize the folder prefix."""
        try:
            return normalize_prefix(v)
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @field_validator("roleArn")
    @classmethod
    def validate_role_arn(cls, v: str) -> str:
        """Validate the role's ARN."""
        try:
            return matches_pattern(v, ROLE_ARN_PATTERN, "roleArn", lower=False)
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e


class FileLibraryPlatformSource(SmarterBasePydanticModel):
    """Smarter API - FileLibraryPlugin.spec.fileLibraryData.source.platform."""

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.source.platform"

    prefix: str = Field(
        ...,
        description=(
            f"{class_identifier}.prefix[str]: the folder of the platform's own bucket, which must be under "
            f"{PLATFORM_FILES_PREFIX}, e.g. {PLATFORM_FILES_PREFIX}syllabi/."
        ),
    )

    @field_validator("prefix", mode="before")
    @classmethod
    def validate_prefix(cls, v: Any) -> str:
        """Validate and normalize the folder prefix, which must be under :data:`PLATFORM_FILES_PREFIX`."""
        try:
            prefix = normalize_prefix(v)
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e
        if not prefix.startswith(PLATFORM_FILES_PREFIX):
            raise SAMValidationError(
                f"{cls.class_identifier}: prefix must be under {PLATFORM_FILES_PREFIX}, the one folder of the "
                f"platform's bucket that a plugin may read: {v}"
            )
        return prefix


class FileLibrarySource(SmarterBasePydanticModel):
    """
    Smarter API - FileLibraryPlugin.spec.fileLibraryData.source.

    Where the files are: an S3 bucket of the operator's, or a folder of the platform's own bucket. Exactly one.
    """

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.source"

    s3: Optional[FileLibraryS3Source] = Field(
        default=None,
        description=f"{class_identifier}.s3[obj]: an S3 bucket in your AWS account, read through an IAM role.",
    )
    platform: Optional[FileLibraryPlatformSource] = Field(
        default=None,
        description=(
            f"{class_identifier}.platform[obj]: a folder under {PLATFORM_FILES_PREFIX} of the platform's own bucket, "
            "read with the platform's own credentials."
        ),
    )

    @model_validator(mode="after")
    def validate_one_source(self) -> "FileLibrarySource":
        """Require exactly one of ``s3`` and ``platform``."""
        if (self.s3 is None) == (self.platform is None):
            raise SAMValidationError(f"{self.class_identifier}: give exactly one of s3 and platform.")
        return self

    @property
    def source_type(self) -> str:
        """Which source this is: :attr:`FileLibrarySourceType.S3` or :attr:`FileLibrarySourceType.PLATFORM`."""
        if self.platform is not None:
            return FileLibrarySourceType.PLATFORM.value
        return FileLibrarySourceType.S3.value


class FileLibraryFilters(SmarterBasePydanticModel):
    """Smarter API - FileLibraryPlugin.spec.fileLibraryData.filters."""

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.filters"

    extensions: Optional[list[str]] = Field(
        default=None,
        description=f"{class_identifier}.extensions[list]: only files with these extensions, e.g. [pdf, png].",
    )
    contentTypes: Optional[list[str]] = Field(
        default=None,
        description=(
            f"{class_identifier}.contentTypes[list]: only files of these content types, which their extensions "
            "decide, e.g. [application/pdf, image/*]."
        ),
    )

    @field_validator("extensions")
    @classmethod
    def validate_extensions(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        """Validate and normalize the extensions."""
        if v is None:
            return None
        try:
            return normalize_extensions(v)
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @field_validator("contentTypes")
    @classmethod
    def validate_content_types(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        """Validate and normalize the content types."""
        if v is None:
            return None
        try:
            return normalize_content_types(v)
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e


class FileLibraryData(SmarterBasePydanticModel):
    """Smarter API - FileLibraryPlugin.spec.fileLibraryData."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    source: FileLibrarySource = Field(..., description=f"{class_identifier}.source[obj]: where the files are.")
    selection: Literal[tuple(FileLibrarySelection.all())] = Field(  # type: ignore[valid-type]
        default=FileLibrarySelection.RANDOM.value,
        description=(
            f"{class_identifier}.selection[str]: how to choose among the files that match. One of: "
            f"{FileLibrarySelection.all()}"
        ),
    )
    filters: FileLibraryFilters = Field(
        default_factory=FileLibraryFilters,
        description=f"{class_identifier}.filters[obj]: which of the source's files the plugin may show.",
    )
    limit: int = Field(
        default=DEFAULT_LIMIT,
        ge=1,
        le=MAX_LIMIT,
        description=f"{class_identifier}.limit[int]: the most files that one tool call returns, 1 to {MAX_LIMIT}.",
    )
    cacheTtl: int = Field(
        default=PluginCacheTtl.FILE_LIBRARY,
        ge=0,
        le=PluginCacheTtl.FILE_LIBRARY_MAX,
        description=(
            f"{class_identifier}.cacheTtl[int]: seconds to cache the listing of the files, at most "
            f"{int(PluginCacheTtl.FILE_LIBRARY_MAX)}. 0 lists them on every call."
        ),
    )

    @field_validator("selection", mode="before")
    @classmethod
    def validate_selection(cls, v: str) -> str:
        """Validate the selection rule."""
        if v not in FileLibrarySelection.all():
            raise SAMValidationError(
                f"{cls.class_identifier}.selection must be one of {FileLibrarySelection.all()}: {v}"
            )
        return v


class SAMFileLibraryPluginSpec(SAMPluginCommonSpec):
    """Smarter API Manifest - FileLibraryPlugin.spec."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    fileLibraryData: FileLibraryData = Field(
        ...,
        description=f"{class_identifier}.fileLibraryData[obj]: the files that the plugin shows, and how it chooses them.",
    )
