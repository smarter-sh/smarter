"""Smarter API Manifest - FileLibraryPlugin.status."""

import os
from typing import ClassVar, Optional

from pydantic import Field

from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.status import (
    SAMPluginCommonStatus,
)

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMFileLibraryPluginStatus(SAMPluginCommonStatus):
    """
    Smarter API Manifest - FileLibraryPlugin.status.

    Adds what the operator needs to give Smarter access to the files (ADR-040). For a bucket, what the operator's IAM
    role needs to trust Smarter: the platform's AWS account, and the external id that Smarter must present. For a cloud
    drive that signs in with OAuth, e.g. Dropbox or OneDrive, whether the plugin is authorized, the url that authorizes
    it, and the redirect url to register with the OAuth app. For Google Drive, the service account's email address,
    with which to share the folder.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    externalId: Optional[str] = Field(
        default=None,
        description=(
            f"{class_identifier}.externalId[str]: the external id that Smarter generated for this {MANIFEST_KIND}. "
            "Your IAM role's trust policy requires it, as the condition sts:ExternalId, so that no other Smarter user "
            "can read your bucket through the role. Read only."
        ),
    )
    platformAccountId: Optional[str] = Field(
        default=None,
        description=(
            f"{class_identifier}.platformAccountId[str]: the AWS account of this Smarter platform, which your IAM "
            "role's trust policy names as the account that may assume it. Read only."
        ),
    )
    authorized: Optional[bool] = Field(
        default=None,
        description=(
            f"{class_identifier}.authorized[bool]: for a cloud drive that signs in with OAuth, whether a person "
            "authorized this plugin to read the drive, and Smarter holds its refresh token. Read only."
        ),
    )
    authorizeUrl: Optional[str] = Field(
        default=None,
        description=(
            f"{class_identifier}.authorizeUrl[str]: for a cloud drive that signs in with OAuth, the url that "
            "authorizes this plugin: open it while signed in to Smarter, and sign in to the drive. Read only."
        ),
    )
    redirectUrl: Optional[str] = Field(
        default=None,
        description=(
            f"{class_identifier}.redirectUrl[str]: for a cloud drive that signs in with OAuth, this platform's "
            "redirect url, which the OAuth app must list. Read only."
        ),
    )
    serviceAccountEmail: Optional[str] = Field(
        default=None,
        description=(
            f"{class_identifier}.serviceAccountEmail[str]: for Google Drive, the email address of the service "
            "account whose key the manifest names. Share the folder with it, as a Viewer. Read only."
        ),
    )
