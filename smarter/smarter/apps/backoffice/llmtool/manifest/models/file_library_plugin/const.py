"""
The constants of the FileLibraryPlugin manifest.

The brokers, the models and the api contract take the kind's name from here. The limits bound what a manifest may ask
for.
"""

from smarter_types import SAMKinds

MANIFEST_KIND = SAMKinds.FILE_LIBRARY_PLUGIN.value
"""The manifest's ``kind``: ``FileLibraryPlugin``."""

MAX_LIMIT = 20
"""The most files that one tool call returns."""
DEFAULT_LIMIT = 5
"""The number of files that a tool call returns when the LLM doesn't ask for fewer."""
MAX_MATCH_LENGTH = 200
"""The longest words, in characters, that the LLM may pass to match against file names and folders."""
MAX_PREFIX_LENGTH = 1024
"""The longest folder prefix, in characters, which is also the longest key that S3 allows."""
MAX_FILTER_ITEMS = 50
"""The most extensions, or content types, that a filter may list."""

LINK_SECONDS = 7 * 24 * 60 * 60
"""
How long a link to a file works at most: seven days, unless its chat session is deleted first.

The link is signed, so nobody can make one, and it names its chat session, so it stops working when the session is
deleted.
"""
DOWNLOAD_SECONDS = 5 * 60
"""How long the url to which a link redirects works: five minutes, long enough for the browser to follow it."""

MAX_DRIVE_FOLDERS = 1000
"""The most folders that the listing of a cloud drive walks, the library's folder and its subfolders together."""
MAX_FOLDER_LENGTH = 1024
"""The longest folder of a cloud drive, in characters: a Dropbox or OneDrive path, or a Google Drive folder's id."""

MAX_SAVED_CHARACTERS = 1_000_000
"""The longest file, in characters, that the LLM may save in a FileStore with one call."""

PLATFORM_FILES_PREFIX = "stackademy/"
"""
The one folder of the platform's own bucket that a FileLibraryPlugin may read, with the platform's own credentials.

The platform's bucket, ``smarter_settings.aws_s3_bucket_name``, also holds its static files, users' uploads and job
logs, so a plugin whose source is ``platform`` lists and opens only the files under this folder: Stackademy's course
files, which every platform's example plugins show.
"""

EXTERNAL_ID_PREFIX = "smarter-"
"""The start of every external id that Smarter generates, so that an operator recognizes it in a trust policy."""

TRUST_POLICY_HELP = (
    "A FileLibraryPlugin reads an S3 bucket in your AWS account through an IAM role that you create. "
    "1) Create a role whose trust policy lets the Smarter platform's role assume it, on the condition "
    "sts:ExternalId equals the externalId in this plugin's status. "
    "2) Give the role s3:ListBucket on the bucket and s3:GetObject on its objects, under the prefix. "
    "3) Set spec.fileLibraryData.source.s3.roleArn to the role's ARN, and apply the manifest again."
)
"""Instructions for creating the operator's role, logged when it can't be assumed."""
