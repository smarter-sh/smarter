"""
PluginDataFileLibrary model for storing the configuration of a FileLibraryPlugin (ADR-040).

A FileLibraryPlugin reads one source, which ``source`` names: an S3 bucket of the operator's, a folder of the
platform's own bucket, or a folder of a cloud drive, e.g. a Dropbox, a OneDrive or a Google Drive. Each source uses its
own fields, and leaves the others empty: :meth:`PluginDataFileLibrary.validate` checks which.
"""

import secrets
from typing import TYPE_CHECKING, Optional, Self, Union

from cache_results import cache_results
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from smarter.apps.backoffice.llmtool.const import PluginCacheTtl
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.const import (
    DEFAULT_LIMIT,
    EXTERNAL_ID_PREFIX,
    MAX_FOLDER_LENGTH,
    MAX_LIMIT,
    MAX_PREFIX_LENGTH,
    PLATFORM_FILES_PREFIX,
    TRUST_POLICY_HELP,
)
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.enum import (
    FileLibraryAccess,
    FileLibrarySelection,
    FileLibrarySourceType,
)
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.spec import (
    BUCKET_PATTERN,
    CLIENT_ID_PATTERN,
    DOMAIN_PATTERN,
    DRIVE_ID_PATTERN,
    GOOGLE_FOLDER_ID_PATTERN,
    KEY_PAIR_ID_PATTERN,
    REGION_PATTERN,
    ROLE_ARN_PATTERN,
    TENANT_PATTERN,
    content_type_of,
    matches_pattern,
    normalize_content_types,
    normalize_drive_folder,
    normalize_extensions,
    normalize_prefix,
    secret_name,
)
from smarter.apps.core.infrastructure.services.remote_storage import RemoteBucket
from smarter.apps.core.secret.models import Secret
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json
from smarter.lib.typing import SmarterDictType

from .plugin_data_base import PluginDataBase
from .plugin_meta import PluginMeta

if TYPE_CHECKING:
    from smarter.apps.backoffice.llmtool.plugin.file.drives.base import (
        CloudDrive,
    )


def new_external_id() -> str:
    """
    Return a new external id, for the trust policy of a FileLibraryPlugin's IAM role.

    :returns: :data:`EXTERNAL_ID_PREFIX` and 32 random hexadecimal digits, e.g. ``smarter-3f1c...``.
    """
    random_part = secrets.token_hex(16)
    return f"{EXTERNAL_ID_PREFIX}{random_part}"


class PluginDataFileLibrary(PluginDataBase):
    """
    Stores the configuration of a FileLibraryPlugin, which shows files from an operator's own S3 bucket.

    The files stay in the operator's bucket. Smarter reads it by assuming the IAM role ``role_arn``, with
    ``external_id``, which Smarter generates when the plugin is first saved and never changes, since the role's trust
    policy names it. A CloudFront distribution in front of the bucket, if ``cloudfront_domain`` is set, serves the
    files instead, with urls signed by the private key in the Secret ``cloudfront_private_key_secret_name``.

    A plugin whose ``source`` is ``platform`` reads a folder under :data:`PLATFORM_FILES_PREFIX` of the platform's
    own bucket instead, with the platform's own credentials: it has no bucket, region, role or CloudFront of its own.

    A plugin of a cloud drive reads ``folder`` and its subfolders, and has no bucket either. A Dropbox or OneDrive
    plugin names the operator's OAuth app, ``oauth_client_id`` and the Secret of its client secret, and keeps the
    tokens that a person authorized in two Secrets of the plugin's owner that Smarter creates, ``oauth_access_token``
    and ``oauth_refresh_token``. A Google Drive plugin names the Secret of a service account's JSON key.

    .. seealso::

        - :class:`PluginDataBase`
        - :py:class:`smarter.apps.backoffice.llmtool.plugin.file.file_library.FileLibraryPlugin`
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name = "Plugin File Library Data"
        verbose_name_plural = "Plugin File Library Data"

    source = models.CharField(
        max_length=16,
        choices=[(value, value) for value in FileLibrarySourceType.all()],
        default=FileLibrarySourceType.S3.value,
        help_text=(
            "Where the files are: the operator's S3 bucket, a folder of the platform's own bucket, or a folder of a "
            "Dropbox, a OneDrive or a Google Drive, or an app's own FileStore."
        ),
    )
    bucket = models.CharField(
        max_length=63, blank=True, default="", help_text="The name of the operator's S3 bucket. Empty for platform."
    )
    region = models.CharField(
        max_length=32, blank=True, default="", help_text="The bucket's region, e.g. us-east-1. Empty for platform."
    )
    prefix = models.CharField(
        max_length=MAX_PREFIX_LENGTH,
        blank=True,
        default="",
        help_text="Only files under this folder, or empty for the whole bucket.",
    )
    role_arn = models.CharField(
        max_length=2048,
        blank=True,
        default="",
        help_text="The IAM role in the operator's account that Smarter assumes. Empty for platform.",
    )
    external_id = models.CharField(
        max_length=64,
        unique=True,
        default=new_external_id,
        editable=False,
        help_text="The external id that the role's trust policy requires. Generated by Smarter, and never changed.",
    )
    cloudfront_domain = models.CharField(
        max_length=253,
        blank=True,
        null=True,
        help_text="The domain of a CloudFront distribution in front of the bucket, which serves the files instead.",
    )
    cloudfront_key_pair_id = models.CharField(
        max_length=64,
        blank=True,
        null=True,
        help_text="The id of the distribution's public key that verifies the signed urls.",
    )
    cloudfront_private_key_secret_name = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        help_text="The name of the Secret that holds the private key that signs the distribution's urls.",
    )
    folder = models.CharField(
        max_length=MAX_FOLDER_LENGTH,
        blank=True,
        default="",
        help_text=(
            "The folder of a cloud drive, with its subfolders: a Dropbox or OneDrive path, e.g. /Course/Slides, or a "
            "Google Drive folder's id. Empty for a bucket, or for the root of a Dropbox or OneDrive."
        ),
    )
    drive_id = models.CharField(
        max_length=256,
        blank=True,
        default="",
        help_text="The id of a OneDrive drive, e.g. a SharePoint document library. Empty for the person's own OneDrive.",
    )
    item_id = models.CharField(
        max_length=256,
        blank=True,
        default="",
        help_text="The drive item id of a OneDrive folder, in place of its path. Empty to use the folder's path.",
    )
    tenant = models.CharField(
        max_length=253,
        blank=True,
        default="",
        help_text="The Microsoft Entra tenant of a OneDrive plugin's app, e.g. common. Empty for other sources.",
    )
    oauth_client_id = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="The client id of the operator's OAuth app at Dropbox or Microsoft. Empty for other sources.",
    )
    oauth_client_secret_secret_name = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="The name of the Secret that holds the OAuth app's client secret. Empty for other sources.",
    )
    service_account_key_secret_name = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="The name of the Secret that holds a Google service account's JSON key. Empty for other sources.",
    )
    oauth_access_token = models.ForeignKey(
        Secret,
        on_delete=models.SET_NULL,
        related_name="+",
        blank=True,
        null=True,
        help_text="The Secret that holds the access token of a drive that signs in with OAuth, which Smarter creates.",
    )
    oauth_refresh_token = models.ForeignKey(
        Secret,
        on_delete=models.SET_NULL,
        related_name="+",
        blank=True,
        null=True,
        help_text="The Secret that holds the refresh token of a drive that signs in with OAuth, which Smarter creates.",
    )
    file_store = models.ForeignKey(
        "storage.FileStore",
        on_delete=models.SET_NULL,
        related_name="plugins",
        blank=True,
        null=True,
        help_text="The FileStore that holds the files. Empty for other sources.",
    )
    access = models.CharField(
        max_length=8,
        choices=[(value, value) for value in FileLibraryAccess.all()],
        default=FileLibraryAccess.READ.value,
        help_text="Whether the plugin reads files, or, in a FileStore, writes or deletes them.",
    )
    selection = models.CharField(
        max_length=16,
        choices=[(value, value) for value in FileLibrarySelection.all()],
        default=FileLibrarySelection.RANDOM.value,
        help_text="How to choose among the files that match.",
    )
    extensions = models.JSONField(
        default=list,
        blank=True,
        encoder=json.SmarterJSONEncoder,
        help_text="Only files with these extensions, e.g. pdf.",
    )
    content_types = models.JSONField(
        default=list,
        blank=True,
        encoder=json.SmarterJSONEncoder,
        help_text="Only files of these content types, e.g. image/* for every image.",
    )
    limit = models.PositiveSmallIntegerField(
        default=DEFAULT_LIMIT,
        validators=[MinValueValidator(1), MaxValueValidator(MAX_LIMIT)],
        help_text="The most files that one tool call returns.",
    )
    cache_ttl = models.PositiveIntegerField(
        default=PluginCacheTtl.FILE_LIBRARY,
        validators=[MaxValueValidator(PluginCacheTtl.FILE_LIBRARY_MAX)],
        help_text="Seconds to cache the listing of the files. 0 lists them on every call.",
    )

    #: The ids of the plugin and of the token Secrets: the foreign keys' columns, which Django adds. Declared for
    #: type checkers.
    plugin_id: int
    file_store_id: Optional[int]
    oauth_access_token_id: Optional[int]
    oauth_refresh_token_id: Optional[int]

    OAUTH_APP_FIELDS = ("source", "oauth_client_id", "tenant")
    """The fields that decide which OAuth app issued the tokens: a change of any of them forgets the tokens."""

    @property
    def return_data_keys(self) -> list[str]:
        """Return the names of what the plugin returns: a list of files."""
        return []

    @property
    def uses_platform_bucket(self) -> bool:
        """Return whether the files are in the platform's own bucket, which Smarter reads with its own credentials."""
        return self.source == FileLibrarySourceType.PLATFORM.value

    @property
    def uses_file_store(self) -> bool:
        """Return whether the files are an app's own, in a FileStore."""
        return self.source == FileLibrarySourceType.FILE_STORE.value

    @property
    def drive_class(self) -> Optional[type["CloudDrive"]]:
        """
        Return the cloud drive that the plugin reads, which says how it signs in and opens files.

        :returns: Its :class:`~smarter.apps.backoffice.llmtool.plugin.file.drives.base.CloudDrive` subclass, or None for
            a bucket.
        """
        # the drives import this model, so the registry is imported when it is needed, not with the model.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.llmtool.plugin.file.drives import (
            CLOUD_DRIVES,
        )

        drive_class = CLOUD_DRIVES.get(self.source)
        return drive_class

    @property
    def uses_drive(self) -> bool:
        """Return whether the files are in a folder of a cloud drive, e.g. Dropbox."""
        return self.drive_class is not None

    @property
    def uses_oauth(self) -> bool:
        """Return whether a person authorizes the plugin with OAuth, in the web console, e.g. for Dropbox."""
        drive_class = self.drive_class
        if drive_class is None:
            return False
        return bool(drive_class.authorizes_with_oauth)

    @property
    def streams_files(self) -> bool:
        """Return whether Smarter streams the files to the browser, rather than redirect it, e.g. for OneDrive."""
        drive_class = self.drive_class
        if drive_class is None:
            return False
        return bool(drive_class.streams_files)

    @property
    def authorized(self) -> Optional[bool]:
        """
        Return whether a person authorized the plugin, and Smarter holds its refresh token.

        :returns: True or False for a drive that signs in with OAuth, or None for a source that needs no authorization.
        """
        if not self.uses_oauth:
            return None
        has_refresh_token = self.oauth_refresh_token_id is not None
        return has_refresh_token

    def forget_authorization(self) -> None:
        """
        Delete the Secrets of the plugin's OAuth tokens, which Smarter created, and forget them.

        The row is updated with a queryset update, so that forgetting is not a change of the plugin's configuration.
        """
        secret_ids = []
        for secret_id in (self.oauth_access_token_id, self.oauth_refresh_token_id):
            if secret_id is not None:
                secret_ids.append(secret_id)
        self.oauth_access_token = None
        self.oauth_refresh_token = None
        if self.pk is not None:
            PluginDataFileLibrary.objects.filter(pk=self.pk).update(oauth_access_token=None, oauth_refresh_token=None)
        Secret.objects.filter(pk__in=secret_ids).delete()

    def oauth_app_changed(self) -> bool:
        """
        Return whether the saved row names another OAuth app, or another source, than this one.

        :returns: True if the plugin is saved, has tokens, and any of :attr:`OAUTH_APP_FIELDS` changed.
        """
        if self.pk is None or self.oauth_refresh_token_id is None:
            return False
        saved = PluginDataFileLibrary.objects.filter(pk=self.pk).values(*self.OAUTH_APP_FIELDS).first()
        if saved is None:
            return False
        for name in self.OAUTH_APP_FIELDS:
            if saved[name] != getattr(self, name):
                return True
        return False

    @property
    def listing_failure_help(self) -> str:
        """
        Return what to log, with the error, when the files can't be listed.

        :returns: The instructions for the operator's IAM role, a cloud drive's own instructions, or nothing for the
            platform's own bucket, which Smarter reads with its own credentials.
        """
        drive_class = self.drive_class
        if drive_class is not None:
            return drive_class.listing_help
        if self.uses_platform_bucket or self.uses_file_store:
            return ""
        return TRUST_POLICY_HELP

    @property
    def remote_bucket(self) -> RemoteBucket:
        """
        Return the bucket, and the role through which Smarter reads it, for the remote storage service.

        The platform's own bucket has no role: Smarter reads it with its own credentials.

        :raises SmarterValueError: If a plugin of the platform's bucket has a prefix outside
            :data:`PLATFORM_FILES_PREFIX`.
        """
        if not self.uses_platform_bucket:
            bucket = RemoteBucket(
                name=self.bucket,
                region=self.region,
                role_arn=self.role_arn,
                external_id=self.external_id,
            )
            return bucket
        # the manifest already refuses such a prefix: this keeps a row changed by other means from reading the
        # platform's static files, uploads or job logs.
        if not self.prefix.startswith(PLATFORM_FILES_PREFIX):
            raise SmarterValueError(f"A plugin of the platform's bucket may read only {PLATFORM_FILES_PREFIX}.")
        bucket = RemoteBucket(
            name=smarter_settings.aws_s3_bucket_name,
            region=smarter_settings.aws_region,
        )
        return bucket

    @property
    def uses_cloudfront(self) -> bool:
        """Return whether a CloudFront distribution serves the files."""
        return bool(self.cloudfront_domain)

    def permits(self, key: str, content_type: Optional[str] = None) -> bool:
        """
        Return whether the filters permit a file.

        :param key: The file's key.
        :param content_type: The content type that the storage reports, or None to go by the key's extension.
        :returns: True if its extension and content type are among the permitted ones, or no filter is set.
        """
        if not key.startswith(self.prefix):
            return False
        if self.extensions:
            extension = key.rsplit(".", 1)[-1].lower() if "." in key else ""
            if extension not in self.extensions:
                return False
        if self.content_types:
            if content_type is None:
                content_type = content_type_of(key)
            family = content_type.split("/", 1)[0]
            family_wildcard = f"{family}/*"
            if content_type not in self.content_types and family_wildcard not in self.content_types:
                return False
        return True

    def validate(self) -> bool:
        """
        Validate the configuration.

        :returns: True.
        :raises SmarterValueError: If a value is out of range, or isn't valid for S3, IAM or CloudFront.
        """
        super().validate()
        if self.selection not in FileLibrarySelection.all():
            raise SmarterValueError(f"selection must be one of {FileLibrarySelection.all()}: {self.selection}")
        for name, value, low, high in (
            ("limit", self.limit, 1, MAX_LIMIT),
            ("cache_ttl", self.cache_ttl, 0, PluginCacheTtl.FILE_LIBRARY_MAX),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise SmarterValueError(f"{name} must be an integer from {low} to {high}: {value}")
        if self.source not in FileLibrarySourceType.all():
            raise SmarterValueError(f"source must be one of {FileLibrarySourceType.all()}: {self.source}")
        validators = {
            FileLibrarySourceType.S3.value: self.validate_s3_source,
            FileLibrarySourceType.PLATFORM.value: self.validate_platform_source,
            FileLibrarySourceType.DROPBOX.value: self.validate_dropbox_source,
            FileLibrarySourceType.ONE_DRIVE.value: self.validate_one_drive_source,
            FileLibrarySourceType.GOOGLE_DRIVE.value: self.validate_google_drive_source,
            FileLibrarySourceType.FILE_STORE.value: self.validate_file_store_source,
        }
        if self.access not in FileLibraryAccess.all():
            raise SmarterValueError(f"access must be one of {FileLibraryAccess.all()}: {self.access}")
        if not self.uses_file_store and self.access != FileLibraryAccess.READ.value:
            raise SmarterValueError("Only the files of a FileStore can be written or deleted.")
        validate_source = validators[self.source]
        try:
            validate_source()
            normalize_prefix(self.prefix)
            normalize_extensions(self.extensions)
            normalize_content_types(self.content_types)
        except ValueError as e:
            raise SmarterValueError(str(e)) from e
        return True

    def validate_s3_source(self) -> None:
        """
        Validate a plugin of the operator's bucket: its bucket, region and role, and its CloudFront, if any.

        :raises ValueError: If a value isn't valid for S3, IAM or CloudFront.
        """
        matches_pattern(self.bucket, BUCKET_PATTERN, "bucket")
        matches_pattern(self.region, REGION_PATTERN, "region")
        matches_pattern(self.role_arn, ROLE_ARN_PATTERN, "role_arn", lower=False)
        if not self.uses_cloudfront:
            return
        matches_pattern(self.cloudfront_domain, DOMAIN_PATTERN, "cloudfront_domain")
        matches_pattern(self.cloudfront_key_pair_id, KEY_PAIR_ID_PATTERN, "cloudfront_key_pair_id", lower=False)
        if not self.cloudfront_private_key_secret_name:
            raise ValueError("cloudfront_private_key_secret_name must name the Secret of the private key.")

    def require_no_bucket(self) -> None:
        """
        Refuse the fields of a bucket in a plugin of a cloud drive.

        :raises ValueError: If a bucket, region, prefix, role or CloudFront is set.
        """
        for name in ("bucket", "region", "prefix", "role_arn", "cloudfront_domain"):
            if getattr(self, name):
                raise ValueError(f"{name} is not used with a cloud drive, and must be empty.")

    def validate_oauth_app(self) -> None:
        """
        Validate the OAuth app of a Dropbox or OneDrive plugin, and its folder's path.

        :raises ValueError: If the client id or the name of its secret's Secret isn't valid, or the path isn't.
        """
        self.require_no_bucket()
        normalize_drive_folder(self.folder)
        matches_pattern(self.oauth_client_id, CLIENT_ID_PATTERN, "oauth_client_id", lower=False)
        secret_name(self.oauth_client_secret_secret_name, "oauth_client_secret_secret_name")

    def validate_dropbox_source(self) -> None:
        """
        Validate a plugin of a Dropbox folder.

        :raises ValueError: If its OAuth app or folder isn't valid, or a field of another source is set.
        """
        self.validate_oauth_app()
        for name in ("drive_id", "item_id", "tenant", "service_account_key_secret_name"):
            if getattr(self, name):
                raise ValueError(f"{name} is not used with Dropbox, and must be empty.")

    def validate_one_drive_source(self) -> None:
        """
        Validate a plugin of a OneDrive folder.

        :raises ValueError: If its OAuth app, tenant, folder, drive or item isn't valid.
        """
        self.validate_oauth_app()
        matches_pattern(self.tenant, TENANT_PATTERN, "tenant")
        for name in ("drive_id", "item_id"):
            value = getattr(self, name)
            if value:
                matches_pattern(value, DRIVE_ID_PATTERN, name, lower=False)
        if self.folder and self.item_id:
            raise ValueError("folder and item_id name the folder twice: give one of them.")
        if self.service_account_key_secret_name:
            raise ValueError("service_account_key_secret_name is not used with OneDrive, and must be empty.")

    def validate_google_drive_source(self) -> None:
        """
        Validate a plugin of a Google Drive folder.

        :raises ValueError: If the folder's id or the name of the key's Secret isn't valid.
        """
        self.require_no_bucket()
        matches_pattern(self.folder, GOOGLE_FOLDER_ID_PATTERN, "folder", lower=False)
        secret_name(self.service_account_key_secret_name, "service_account_key_secret_name")
        for name in ("drive_id", "item_id", "tenant", "oauth_client_id", "oauth_client_secret_secret_name"):
            if getattr(self, name):
                raise ValueError(f"{name} is not used with Google Drive, and must be empty.")

    def validate_platform_source(self) -> None:
        """
        Validate a plugin of the platform's own bucket: a folder under :data:`PLATFORM_FILES_PREFIX`, and nothing else.

        :raises ValueError: If the prefix is outside that folder, or a bucket, region, role or CloudFront is set.
        """
        if not normalize_prefix(self.prefix).startswith(PLATFORM_FILES_PREFIX):
            raise ValueError(f"prefix must be under {PLATFORM_FILES_PREFIX}: {self.prefix}")
        for name in ("bucket", "region", "role_arn", "cloudfront_domain"):
            if getattr(self, name):
                raise ValueError(f"{name} is not used with the platform's bucket, and must be empty.")

    def validate_file_store_source(self) -> None:
        """
        Validate a plugin of a FileStore, which belongs to the plugin's owner.

        A FileStore that was deleted since leaves the plugin without one, and its calls then say so.

        :raises ValueError: If the FileStore is somebody else's, or a field of another source is set.
        """
        self.require_no_bucket()
        for name in ("folder", "drive_id", "item_id", "tenant", "oauth_client_id", "service_account_key_secret_name"):
            if getattr(self, name):
                raise ValueError(f"{name} is not used with a FileStore, and must be empty.")
        if self.file_store is not None and self.file_store.user_profile_id != self.plugin.user_profile_id:
            raise ValueError("the FileStore must belong to the plugin's owner.")

    def save(self, *args, **kwargs):
        """
        Normalize the prefix and filters, validate, and save.

        A change of source, or of the OAuth app, forgets the tokens first (:meth:`forget_authorization`): they were
        issued to another app.
        """
        try:
            self.prefix = normalize_prefix(self.prefix)
            self.extensions = normalize_extensions(self.extensions)
            self.content_types = normalize_content_types(self.content_types)
        except ValueError as e:
            raise SmarterValueError(str(e)) from e
        if self.oauth_app_changed():
            self.forget_authorization()
        super().save(*args, **kwargs)

    def data(self, params: Optional[SmarterDictType] = None) -> SmarterDictType:
        """
        Return the configuration of the plugin, without its role or keys.

        :param params: Optional parameters for future extensibility (currently unused).
        :returns: The configuration.
        """
        return {
            "source": self.source,
            "bucket": self.bucket,
            "prefix": self.prefix,
            "folder": self.folder,
            "selection": self.selection,
            "extensions": self.extensions,
            "content_types": self.content_types,
            "limit": self.limit,
        }

    def sanitized_return_data(self, params: Optional[SmarterDictType] = None) -> SmarterDictType:
        """
        Return the configuration of the plugin, without its role or keys.

        The files are returned by
        :py:meth:`smarter.apps.backoffice.llmtool.plugin.file.file_library.FileLibraryPlugin.tool_call_fetch_plugin_response`.

        :param params: Unused.
        :returns: The configuration.
        """
        return self.data(params)

    def s3_manifest_data(self) -> SmarterDictType:
        """
        Return ``source.s3`` of the manifest: the bucket, its role, and its CloudFront, if any.

        :returns: The section. ``cloudfront`` is None if the plugin doesn't use it.
        """
        cloudfront: Optional[SmarterDictType] = None
        if self.uses_cloudfront:
            cloudfront = {
                "domain": self.cloudfront_domain,
                "keyPairId": self.cloudfront_key_pair_id,
                "privateKey": self.cloudfront_private_key_secret_name,
            }
        s3 = {
            "bucket": self.bucket,
            "region": self.region,
            "prefix": self.prefix,
            "roleArn": self.role_arn,
            "cloudfront": cloudfront,
        }
        return s3

    def platform_manifest_data(self) -> SmarterDictType:
        """
        Return ``source.platform`` of the manifest: the folder of the platform's bucket.

        :returns: The section.
        """
        return {"prefix": self.prefix}

    def dropbox_manifest_data(self) -> SmarterDictType:
        """
        Return ``source.dropbox`` of the manifest: the folder, and the OAuth app.

        :returns: The section, with the name of the client secret's Secret.
        """
        dropbox = {
            "folder": self.folder,
            "clientId": self.oauth_client_id,
            "clientSecret": self.oauth_client_secret_secret_name,
        }
        return dropbox

    def one_drive_manifest_data(self) -> SmarterDictType:
        """
        Return ``source.oneDrive`` of the manifest: the folder or its item, the drive, and the OAuth app.

        :returns: The section, with the name of the client secret's Secret.
        """
        one_drive = {
            "folder": self.folder,
            "itemId": self.item_id or None,
            "driveId": self.drive_id or None,
            "tenant": self.tenant,
            "clientId": self.oauth_client_id,
            "clientSecret": self.oauth_client_secret_secret_name,
        }
        return one_drive

    def google_drive_manifest_data(self) -> SmarterDictType:
        """
        Return ``source.googleDrive`` of the manifest: the folder's id, and the Secret of the service account's key.

        :returns: The section.
        """
        google_drive = {
            "folderId": self.folder,
            "serviceAccountKey": self.service_account_key_secret_name,
        }
        return google_drive

    def file_store_manifest_data(self) -> SmarterDictType:
        """
        Return ``source.fileStore`` of the manifest: the FileStore's name, and what the plugin does with its files.

        :returns: The section. The name is ``deleted`` if the FileStore no longer exists.
        """
        name = self.file_store.name if self.file_store is not None else "deleted"
        return {"name": name, "access": self.access}

    def manifest_data(self) -> SmarterDictType:
        """
        Return the ``spec.fileLibraryData`` section of the plugin manifest.

        A Secret, e.g. a private key, a client secret or a service account's key, is rendered as its name, never its
        value.

        :returns: The manifest section, in camelCase.
        """
        builders = {
            FileLibrarySourceType.S3.value: self.s3_manifest_data,
            FileLibrarySourceType.PLATFORM.value: self.platform_manifest_data,
            FileLibrarySourceType.DROPBOX.value: self.dropbox_manifest_data,
            FileLibrarySourceType.ONE_DRIVE.value: self.one_drive_manifest_data,
            FileLibrarySourceType.GOOGLE_DRIVE.value: self.google_drive_manifest_data,
            FileLibrarySourceType.FILE_STORE.value: self.file_store_manifest_data,
        }
        build = builders[self.source]
        source: SmarterDictType = {self.source: build()}
        return {
            "source": source,
            "selection": self.selection,
            "filters": {
                "extensions": self.extensions or None,
                "contentTypes": self.content_types or None,
            },
            "limit": self.limit,
            "cacheTtl": self.cache_ttl,
        }

    @classmethod
    def get_cached_data_by_plugin(
        cls, plugin: PluginMeta, invalidate: bool = False
    ) -> Union["PluginDataFileLibrary", None]:
        """
        Return the PluginDataFileLibrary of a plugin, with caching.

        :param plugin: The plugin whose data should be retrieved.
        :param invalidate: If True, invalidate the cache before retrieving.
        :returns: The PluginDataFileLibrary instance.
        :raises PluginDataFileLibrary.DoesNotExist: If the plugin has no file library data.
        """
        found = cls.get_cached_object(invalidate=invalidate, plugin=plugin)
        return found

    # pylint: disable=W0221
    @classmethod
    def get_cached_object(
        cls,
        *args,
        invalidate: Optional[bool] = False,
        pk: Optional[int] = None,
        plugin: Optional[PluginMeta] = None,
        **kwargs,
    ) -> Optional[Self]:
        """
        Retrieve a model instance by primary key or by plugin, with caching.

        :param invalidate: If True, invalidate the cache for this query before retrieving the object.
        :param pk: The primary key of the model instance to retrieve.
        :param plugin: The PluginMeta instance associated with the data to retrieve.
        :returns: The model instance.
        :raises PluginDataFileLibrary.DoesNotExist: If the plugin has no file library data.
        """

        # mypy types cls.objects inside a nested function as an unbound Self, so
        # the getter reads through the concrete class, and the caller narrows.
        model: type[PluginDataFileLibrary] = cls

        @cache_results()
        def _get_model_by_plugin_meta(plugin_id: int) -> Optional["PluginDataFileLibrary"]:
            """
            Read the PluginDataFileLibrary of a plugin from the database.

            The result is cached, by the plugin's id.

            :param plugin_id: The id of the plugin's PluginMeta.
            :returns: The PluginDataFileLibrary, with its plugin.
            :raises DoesNotExist: If the plugin has no PluginDataFileLibrary, which isn't cached.
            """
            try:
                return model.objects.prefetch_related("plugin").get(plugin_id=plugin_id)
            except cls.DoesNotExist as e:
                raise cls.DoesNotExist(f"PluginDataFileLibrary with plugin_id {plugin_id} does not exist.") from e

        if invalidate and plugin:
            _get_model_by_plugin_meta.invalidate(plugin.id)  # type: ignore[union-attr]

        retval: Optional[Self] = None
        if pk:
            cached = super().get_cached_object(invalidate=invalidate, pk=pk, **kwargs)
            retval = cached if isinstance(cached, cls) else None
        if plugin:
            found = _get_model_by_plugin_meta(plugin.id)
            retval = found if isinstance(found, cls) else None
        return retval
