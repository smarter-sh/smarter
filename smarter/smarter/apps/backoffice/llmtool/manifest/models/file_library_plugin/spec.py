"""
The ``spec`` section of a FileLibraryPlugin manifest.

A FileLibraryPlugin shows the LLM's readers files from storage that the operator keeps: images, slides, handouts,
documents. Smarter never copies the files. It lists them, chooses some by the manifest's ``selection`` rule, and gives
the LLM a link to Smarter for each one, which records the open, then redirects to a url that works for a few minutes
(ADR-040).

The source is one of these, exactly one per plugin:

- ``fileStore``, a FileStore of the plugin's owner: an app's own files (ADR-054). It is the one source that a plugin may
  also change: ``access`` says whether the plugin reads, writes or deletes.

- ``s3``, an S3 bucket in the operator's account, which Smarter reads by assuming an IAM role there. The role's trust
  policy names the external id that Smarter generates for the plugin, which ``describe`` shows in the status. A
  CloudFront distribution in front of the bucket, if any, serves the files instead, with urls that the operator's
  own private key signs.
- ``platform``, a folder under ``stackademy/`` of the platform's own bucket, which Smarter reads with its own
  credentials. Every platform's Stackademy example plugins use it, so they need no bucket or role of their own.
- ``dropbox``, a folder of a Dropbox, which Smarter reads with OAuth tokens that a person with access to it
  authorizes in the web console, through the operator's own Dropbox app.
- ``oneDrive``, a folder of a OneDrive or SharePoint drive, read the same way, through the operator's own app in
  Microsoft Entra ID.
- ``googleDrive``, a folder of a Google Drive that the operator shares with a Google Cloud service account, whose JSON
  key is in a Smarter Secret.

A cloud drive's folder includes its subfolders. Dropbox, OneDrive and Google Drive are the drives so far.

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
      # or, instead of s3, one of:
      #   fileStore:
      #     name: clinic_documents         # the FileStore's name
      #     access: write                  # read (the default), write or delete
      #   platform:
      #     prefix: stackademy/syllabi/    # a folder under stackademy/ of the platform's own bucket
      #   dropbox:
      #     folder: /Course/Slides         # a Dropbox path, or empty for the whole Dropbox
      #     clientId: a1b2c3d4e5f6g7h      # the Dropbox app's key
      #     clientSecret: dropbox_secret   # the name of the Smarter Secret that holds the app's secret
      #   oneDrive:
      #     folder: /Course/Slides         # a path in the drive, or itemId: a folder's drive item id
      #     clientId: 00000000-0000-0000-0000-000000000000
      #     clientSecret: onedrive_secret
      #   googleDrive:
      #     folderId: 1AbCdEfGhIjKlMnOpQrStUvWxYz   # the folder's id, from its url
      #     serviceAccountKey: google_key  # the name of the Smarter Secret that holds the JSON key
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

from pydantic import Field, ValidationInfo, field_validator, model_validator

from smarter.apps.backoffice.llmtool.const import PluginCacheTtl
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.spec import (
    SAMPluginCommonSpec,
)
from smarter.apps.core.manifest.models import SmarterBasePydanticModel
from smarter.lib.manifest.exceptions import SAMValidationError

from .const import (
    DEFAULT_LIMIT,
    MANIFEST_KIND,
    MAX_FILTER_ITEMS,
    MAX_FOLDER_LENGTH,
    MAX_LIMIT,
    MAX_PREFIX_LENGTH,
    PLATFORM_FILES_PREFIX,
)
from .enum import FileLibraryAccess, FileLibrarySelection, FileLibrarySourceType

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this part of the manifest in the messages of validation errors, e.g. ``FileLibraryPlugin.spec``."""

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
CLIENT_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,255}$")
"""An OAuth app's client id, e.g. a Dropbox app key or a Microsoft application (client) id."""
TENANT_PATTERN = re.compile(r"^[A-Za-z0-9.-]{1,253}$")
"""A Microsoft tenant: ``common``, ``organizations``, ``consumers``, a directory's id or one of its domains."""
DRIVE_ID_PATTERN = re.compile(r"^[A-Za-z0-9!_.-]{1,256}$")
"""The id of a OneDrive drive, or of one of its items, e.g. ``b!x3...`` or ``01BYE5RZ6QN3ZWBTUFOFD3GSPGOHDJD36K``."""
GOOGLE_FOLDER_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{10,256}$")
"""The id of a Google Drive folder, the last part of its url, e.g. ``1AbCdEfGhIjKlMnOpQrStUvWxYz``."""
SECRET_NAME_PATTERN = re.compile(r"^[^\s{}]{1,255}$")
"""The name of a Smarter Secret: no spaces or braces, so that a pasted key or JSON document is refused."""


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


def normalize_drive_folder(value: Any) -> str:
    """
    Validate and normalize the folder of a Dropbox or a OneDrive, as a path.

    :param value: The path, e.g. ``Course/Slides/``. A leading slash is added and a trailing one removed.
    :returns: The path, e.g. ``/Course/Slides``, or an empty string for the drive's root.
    :raises ValueError: If the path isn't a string, is too long, or climbs out of its folder with ``..``.
    """
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"folder must be a string: {value}")
    stripped = value.strip().strip("/")
    if not stripped:
        return ""
    if len(stripped) >= MAX_FOLDER_LENGTH:
        raise ValueError(f"folder may have at most {MAX_FOLDER_LENGTH} characters.")
    for part in stripped.split("/"):
        if part in ("", ".", ".."):
            raise ValueError(f"folder must be a plain path, without empty, . or .. parts: {value}")
    folder = f"/{stripped}"
    return folder


def secret_name(value: Any, what: str) -> str:
    """
    Validate the name of a Smarter Secret that a manifest names, e.g. its OAuth app's client secret.

    :param value: The name.
    :param what: What the Secret holds, for the error, e.g. ``clientSecret``.
    :returns: The name, stripped.
    :raises ValueError: If it isn't a name: empty, with spaces, or a key or JSON document pasted in its place.
    """
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{what} must be the name of a Smarter Secret.")
    name = value.strip()
    if "BEGIN" in name or not SECRET_NAME_PATTERN.match(name):
        raise ValueError(f"{what} must be the name of a Smarter Secret, never the value itself.")
    return name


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
    """The CloudFront distribution that serves the files of an S3 bucket, and the key that signs their URLs."""

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.source.s3.cloudfront"

    domain: str = Field(
        ...,
        description="The domain name of the distribution, e.g. files.example.com.",
    )
    keyPairId: str = Field(
        ...,
        description=(
            "The id of the public key, in the distribution's key group, that "
            "verifies the urls that Smarter signs, e.g. K2JCJMDEHXQW5F."
        ),
    )
    privateKey: str = Field(
        ...,
        description=(
            "The name of the Smarter Secret that holds the matching RSA private "
            "key, in PEM format. The key itself is never included in the manifest."
        ),
    )

    @field_validator("domain")
    @classmethod
    def validate_domain(cls, v: str) -> str:
        """
        Validate the distribution's domain.

        :param v: The domain.
        :returns: The domain, in lower case.
        :raises SAMValidationError: If it is not valid.
        """
        try:
            return matches_pattern(v, DOMAIN_PATTERN, "domain")
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @field_validator("keyPairId")
    @classmethod
    def validate_key_pair_id(cls, v: str) -> str:
        """
        Validate the public key's id.

        :param v: The id.
        :returns: The id.
        :raises SAMValidationError: If it is not valid.
        """
        try:
            return matches_pattern(v, KEY_PAIR_ID_PATTERN, "keyPairId", lower=False)
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @field_validator("privateKey")
    @classmethod
    def validate_private_key(cls, v: str) -> str:
        """
        Validate that the private key is the name of a Secret, not empty.

        :param v: The Secret's name.
        :returns: The name.
        :raises SAMValidationError: If it is empty.
        """
        try:
            return secret_name(v, "privateKey")
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}.{e}") from e


class FileLibraryS3Source(SmarterBasePydanticModel):
    """An S3 bucket in the operator's own AWS account, which Smarter reads through an IAM role."""

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.source.s3"

    bucket: str = Field(..., description="The name of the bucket.")
    region: str = Field(..., description="The AWS region of the bucket, e.g. us-east-1.")
    prefix: str = Field(
        default="",
        description=("Only files under this folder, e.g. slides/, or empty for the whole " "bucket."),
    )
    roleArn: str = Field(
        ...,
        description=(
            "The ARN of the IAM role in your account that Smarter assumes to read "
            "the bucket. Its trust policy requires the externalId in the plugin's status."
        ),
    )
    cloudfront: Optional[FileLibraryCloudFront] = Field(
        default=None,
        description=("Optional, a CloudFront distribution in front of the bucket, which " "serves the files instead."),
    )

    @field_validator("bucket")
    @classmethod
    def validate_bucket(cls, v: str) -> str:
        """
        Validate the bucket's name.

        :param v: The bucket's name.
        :returns: The name, in lower case.
        :raises SAMValidationError: If it is not valid.
        """
        try:
            return matches_pattern(v, BUCKET_PATTERN, "bucket")
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @field_validator("region")
    @classmethod
    def validate_region(cls, v: str) -> str:
        """
        Validate the bucket's region.

        :param v: The region.
        :returns: The region, in lower case.
        :raises SAMValidationError: If it is not valid.
        """
        try:
            return matches_pattern(v, REGION_PATTERN, "region")
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @field_validator("prefix", mode="before")
    @classmethod
    def validate_prefix(cls, v: Any) -> str:
        """
        Validate and normalize the folder prefix.

        :param v: The prefix.
        :returns: The normalized prefix.
        :raises SAMValidationError: If it is not valid.
        """
        try:
            return normalize_prefix(v)
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @field_validator("roleArn")
    @classmethod
    def validate_role_arn(cls, v: str) -> str:
        """
        Validate the role's ARN.

        :param v: The ARN.
        :returns: The ARN.
        :raises SAMValidationError: If it is not valid.
        """
        try:
            return matches_pattern(v, ROLE_ARN_PATTERN, "roleArn", lower=False)
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e


class FileLibraryPlatformSource(SmarterBasePydanticModel):
    """A folder of the S3 bucket that belongs to the Smarter platform."""

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.source.platform"

    prefix: str = Field(
        ...,
        description="The folder of the platform's own bucket. It must be under stackademy/, e.g. stackademy/syllabi/.",
    )

    @field_validator("prefix", mode="before")
    @classmethod
    def validate_prefix(cls, v: Any) -> str:
        """
        Validate and normalize the folder prefix, which must be under :data:`PLATFORM_FILES_PREFIX`.

        :param v: The prefix.
        :returns: The normalized prefix.
        :raises SAMValidationError: If it is not valid, or is outside that folder.
        """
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


class FileLibraryOAuthApp(SmarterBasePydanticModel):
    """
    The operator's own OAuth app at a cloud drive's provider, through which a person authorizes Smarter.

    The app's redirect url is the platform's ``/llm-tools/oauth/callback/``, which the plugin's status shows.
    """

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.source.oauth"

    clientId: str = Field(
        ...,
        description="The client id of your OAuth app at the provider.",
    )
    clientSecret: str = Field(
        ...,
        description=(
            "The name of the Smarter Secret that holds your OAuth app's client "
            "secret. The secret itself is never included in the manifest."
        ),
    )

    @field_validator("clientId")
    @classmethod
    def validate_client_id(cls, v: str) -> str:
        """
        Validate the client id.

        :param v: The client id.
        :returns: The client id.
        :raises SAMValidationError: If it is not valid.
        """
        try:
            return matches_pattern(v, CLIENT_ID_PATTERN, "clientId", lower=False)
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @field_validator("clientSecret")
    @classmethod
    def validate_client_secret(cls, v: str) -> str:
        """
        Validate that the client secret is the name of a Secret.

        :param v: The Secret's name.
        :returns: The name.
        :raises SAMValidationError: If it is empty.
        """
        try:
            return secret_name(v, "clientSecret")
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}.{e}") from e


class FileLibraryDropboxSource(FileLibraryOAuthApp):
    """A folder of a Dropbox, which Smarter reads through the operator's Dropbox app."""

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.source.dropbox"

    folder: str = Field(
        default="",
        description=(
            "The folder, with its subfolders, e.g. /Course/Slides, or empty for the "
            "whole Dropbox, or the whole app folder of an app with App folder access."
        ),
    )

    @field_validator("folder", mode="before")
    @classmethod
    def validate_folder(cls, v: Any) -> str:
        """
        Validate and normalize the folder's path.

        :param v: The path.
        :returns: The normalized path.
        :raises SAMValidationError: If it is not valid.
        """
        try:
            return normalize_drive_folder(v)
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e


class FileLibraryOneDriveSource(FileLibraryOAuthApp):
    """
    A folder of a OneDrive or SharePoint drive, which Smarter reads through the operator's Microsoft app.

    The folder is a path, ``folder``, or a drive item's id, ``itemId``, in the authorizing person's own OneDrive, or in
    the drive ``driveId``, e.g. a SharePoint document library.
    """

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.source.oneDrive"

    folder: str = Field(
        default="",
        description=(
            "The folder's path in the drive, with its subfolders, e.g. " "/Course/Slides, or empty for the whole drive."
        ),
    )
    itemId: Optional[str] = Field(
        default=None,
        description="The drive item id of the folder, which can be given in place of its path.",
    )
    driveId: Optional[str] = Field(
        default=None,
        description=(
            "Optional, the id of the drive, e.g. a SharePoint document library. By "
            "default, the OneDrive of the person who authorizes the plugin."
        ),
    )
    tenant: str = Field(
        default="common",
        description=(
            "The Microsoft Entra tenant that signs people in: common (the default), "
            "organizations, consumers, or your directory's id or domain for an app of one organization."
        ),
    )

    @field_validator("folder", mode="before")
    @classmethod
    def validate_folder(cls, v: Any) -> str:
        """
        Validate and normalize the folder's path.

        :param v: The path.
        :returns: The normalized path.
        :raises SAMValidationError: If it is not valid.
        """
        try:
            return normalize_drive_folder(v)
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @field_validator("itemId", "driveId")
    @classmethod
    def validate_ids(cls, v: Optional[str], info: ValidationInfo) -> Optional[str]:
        """
        Validate a drive's or an item's id.

        :param v: The id, or None.
        :param info: The field that is validated.
        :returns: The id, or None.
        :raises SAMValidationError: If it is not valid.
        """
        if v is None:
            return None
        try:
            field_name = info.field_name or "id"
            return matches_pattern(v, DRIVE_ID_PATTERN, field_name, lower=False)
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @field_validator("tenant")
    @classmethod
    def validate_tenant(cls, v: str) -> str:
        """
        Validate the tenant.

        :param v: The tenant.
        :returns: The tenant, in lower case.
        :raises SAMValidationError: If it is not valid.
        """
        try:
            return matches_pattern(v, TENANT_PATTERN, "tenant")
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @model_validator(mode="after")
    def validate_folder_or_item(self) -> "FileLibraryOneDriveSource":
        """
        Refuse both a folder's path and its item id: the folder is one or the other.

        :returns: The source.
        :raises SAMValidationError: If it has both.
        """
        if self.folder and self.itemId:
            raise SAMValidationError(f"{self.class_identifier}: give folder or itemId, not both.")
        return self


class FileLibraryGoogleDriveSource(SmarterBasePydanticModel):
    """
    A folder of a Google Drive.

    Smarter reads the folder as a Google Cloud service account, which the operator shares the folder with.
    """

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.source.googleDrive"

    folderId: str = Field(
        ...,
        description=("The id of the folder, with its subfolders: the last part of its url, " "after folders/."),
    )
    serviceAccountKey: str = Field(
        ...,
        description=(
            "The name of the Smarter Secret that holds the service "
            "account's JSON key. The key itself is never included in the manifest."
        ),
    )

    @field_validator("folderId")
    @classmethod
    def validate_folder_id(cls, v: str) -> str:
        """
        Validate the folder's id.

        :param v: The id.
        :returns: The id.
        :raises SAMValidationError: If it is not valid.
        """
        try:
            return matches_pattern(v, GOOGLE_FOLDER_ID_PATTERN, "folderId", lower=False)
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @field_validator("serviceAccountKey")
    @classmethod
    def validate_service_account_key(cls, v: str) -> str:
        """
        Validate that the key is the name of a Secret.

        :param v: The Secret's name.
        :returns: The name.
        :raises SAMValidationError: If it is empty.
        """
        try:
            return secret_name(v, "serviceAccountKey")
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}.{e}") from e


class FileLibraryFileStoreSource(SmarterBasePydanticModel):
    """A FileStore, which holds the files that an application makes."""

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.source.fileStore"

    name: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="The name of your FileStore, which holds the app's own files.",
    )
    access: Literal[tuple(FileLibraryAccess.all())] = Field(  # type: ignore[valid-type]
        default=FileLibraryAccess.READ.value,
        description=(
            "What the plugin does: read finds files and links to them, write saves a "
            "file or replaces it, and delete deletes one. Use a plugin for each that the app needs."
        ),
    )


class FileLibrarySource(SmarterBasePydanticModel):
    """
    The location of a FileLibraryPlugin's files.

    Where the files are: an S3 bucket of the operator's, a folder of the platform's own bucket, a folder of a cloud
    drive, or an app's own FileStore. Exactly one.
    """

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.source"

    s3: Optional[FileLibraryS3Source] = Field(
        default=None,
        description="An S3 bucket in your AWS account, read through an IAM role.",
    )
    platform: Optional[FileLibraryPlatformSource] = Field(
        default=None,
        description=(
            f"A folder under {PLATFORM_FILES_PREFIX} of the platform's own bucket, "
            "read with the platform's own credentials."
        ),
    )
    dropbox: Optional[FileLibraryDropboxSource] = Field(
        default=None,
        description="A folder of a Dropbox, read through your Dropbox app.",
    )
    oneDrive: Optional[FileLibraryOneDriveSource] = Field(
        default=None,
        description=("A folder of a OneDrive or SharePoint drive, read through your app in " "Microsoft Entra ID."),
    )
    googleDrive: Optional[FileLibraryGoogleDriveSource] = Field(
        default=None,
        description=("A folder of a Google Drive, shared with a Google Cloud service " "account."),
    )

    fileStore: Optional[FileLibraryFileStoreSource] = Field(
        default=None,
        description="A FileStore, which holds the files that an application makes.",
    )

    def given_sources(self) -> list[str]:
        """
        Return the sources that the manifest gives.

        :returns: Their names, e.g. ``["dropbox"]``.
        """
        sources = {
            FileLibrarySourceType.S3.value: self.s3,
            FileLibrarySourceType.PLATFORM.value: self.platform,
            FileLibrarySourceType.DROPBOX.value: self.dropbox,
            FileLibrarySourceType.ONE_DRIVE.value: self.oneDrive,
            FileLibrarySourceType.GOOGLE_DRIVE.value: self.googleDrive,
            FileLibrarySourceType.FILE_STORE.value: self.fileStore,
        }
        given = []
        for name, source in sources.items():
            if source is not None:
                given.append(name)
        return given

    @model_validator(mode="after")
    def validate_one_source(self) -> "FileLibrarySource":
        """
        Require exactly one source.

        :returns: The source.
        :raises SAMValidationError: If it has none, or more than one.
        """
        if len(self.given_sources()) != 1:
            raise SAMValidationError(
                f"{self.class_identifier}: give exactly one of {', '.join(FileLibrarySourceType.all())}."
            )
        return self

    @property
    def source_type(self) -> str:
        """Return which source this is: one of :class:`FileLibrarySourceType`."""
        given = self.given_sources()
        source = given[0]
        return source


class FileLibraryFilters(SmarterBasePydanticModel):
    """The files of the source that the plugin may show, by extension and content type."""

    class_identifier: ClassVar[str] = f"{MODULE_IDENTIFIER}.filters"

    extensions: Optional[list[str]] = Field(
        default=None,
        description="The extensions of the files that the plugin may show, e.g. [pdf, png].",
    )
    contentTypes: Optional[list[str]] = Field(
        default=None,
        description=(
            "Only files of these content types, which their extensions " "decide, e.g. [application/pdf, image/*]."
        ),
    )

    @field_validator("extensions")
    @classmethod
    def validate_extensions(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        """
        Validate and normalize the extensions.

        :param v: The extensions, or None.
        :returns: The normalized extensions, or None.
        :raises SAMValidationError: If it is not valid.
        """
        if v is None:
            return None
        try:
            return normalize_extensions(v)
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e

    @field_validator("contentTypes")
    @classmethod
    def validate_content_types(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        """
        Validate and normalize the content types.

        :param v: The content types, or None.
        :returns: The normalized content types, or None.
        :raises SAMValidationError: If it is not valid.
        """
        if v is None:
            return None
        try:
            return normalize_content_types(v)
        except ValueError as e:
            raise SAMValidationError(f"{cls.class_identifier}: {e}") from e


class FileLibraryData(SmarterBasePydanticModel):
    """The files of a FileLibraryPlugin, and how the plugin searches and shows them."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    source: FileLibrarySource = Field(..., description="The location of the files.")
    selection: Literal[tuple(FileLibrarySelection.all())] = Field(  # type: ignore[valid-type]
        default=FileLibrarySelection.RANDOM.value,
        description=("How to choose among the files that match. One of: " f"{FileLibrarySelection.all()}"),
    )
    filters: FileLibraryFilters = Field(
        default_factory=FileLibraryFilters,
        description="The rules that decide which files of the source the plugin may show.",
    )
    limit: int = Field(
        default=DEFAULT_LIMIT,
        ge=1,
        le=MAX_LIMIT,
        description=f"The most files that one tool call returns, 1 to {MAX_LIMIT}.",
    )
    cacheTtl: int = Field(
        default=PluginCacheTtl.FILE_LIBRARY,
        ge=0,
        le=PluginCacheTtl.FILE_LIBRARY_MAX,
        description=(
            "The number of seconds for which the list of files is cached, at most 86400. With 0, the files are "
            "listed on every call."
        ),
    )

    @field_validator("selection", mode="before")
    @classmethod
    def validate_selection(cls, v: str) -> str:
        """
        Validate the selection rule.

        :param v: The rule.
        :returns: The rule.
        :raises SAMValidationError: If there is no such rule.
        """
        if v not in FileLibrarySelection.all():
            raise SAMValidationError(
                f"{cls.class_identifier}.selection must be one of {FileLibrarySelection.all()}: {v}"
            )
        return v


class SAMFileLibraryPluginSpec(SAMPluginCommonSpec):
    """The ``spec`` of a FileLibraryPlugin manifest: the plugin fields, and the files that the tool can find."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    fileLibraryData: FileLibraryData = Field(
        ...,
        description="The location of the files, and how the plugin searches and shows them.",
    )
