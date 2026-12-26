"""
Constants for the storage app.

They define the names shared with the stored procedures and the private bucket, and the thresholds and intervals of the
storage lifecycle (ADR-054).
"""

from pathlib import Path

from django.utils.translation import gettext_noop

namespace = "storage"
presentation_app_name = gettext_noop("Storage")
"""The app's display name, e.g. in the Django admin.

It is marked for translation here, and translated where it is displayed.
"""

PROCEDURES_PATH = Path(__file__).parent / "data" / "app-databases.sql"
"""The path of the SQL file that defines the stored procedures for managing app databases."""

PROCEDURES_DATABASE = "smarter_app_storage"
"""The name of the database that contains the stored procedures, and nothing else."""

STORAGE_ACCOUNT = "smarter_app_storage"
"""The database account with which Smarter calls the stored procedures.

It is also the name of the Secret that holds the account's password.
"""

GRANTED_PROCEDURES = (
    "create_app_database",
    "open_app_database",
    "close_app_database",
    "drop_app_database",
    "app_database_sizes",
)
"""The stored procedures that :data:`STORAGE_ACCOUNT` has permission to execute.

It has no permission to execute the helper procedures that these call internally.
"""

APP_DATABASE_PREFIX = "app_"
"""The prefix of the name of every app database.

The stored procedures reject any name without it.
"""

TASK_NAME_PREFIX = "smarter.apps.storage.tasks"
"""The prefix of the app's Celery task names, e.g. ``smarter.apps.storage.tasks.provision_database``."""

MEGABYTE = 1024 * 1024
"""The number of bytes in a megabyte, the unit in which manifests specify size limits."""

WARNING_PERCENT = 80
"""The storage utilization, as a percentage of the limit, at which the owner is warned."""

FIRST_NOTICE_DAYS = 30
"""The number of days before a scheduled deletion at which the owner is first notified."""

FINAL_NOTICE_DAYS = 7
"""The number of days before a scheduled deletion at which the owner receives the final notice.

It is also the minimum notice period: data is never deleted sooner than this after the final notice, regardless of the
date in the manifest.
"""

MIN_UNUSED_DAYS = 60
"""The minimum number of days of inactivity that a manifest may specify before its data is deleted.

It guarantees at least 30 days between the last use of the data and the first deletion notice.
"""

FINAL_BACKUP_DAYS = 30
"""The retention period, in days, of the final backup of deleted storage.

It is enforced by the bucket's lifecycle rule for :data:`DELETED_PREFIX`.
"""

BACKUP_PREFIX = "app-storage/backups"
"""The key prefix, in the private bucket, of database backups.

These are the nightly backups, those taken before a script runs, and those that an owner requests.
"""

DELETED_PREFIX = "app-storage/deleted"
"""The key prefix, in the private bucket, of deleted data that is retained temporarily.

It holds the final backups of deleted databases, the files of deleted FileStores, and copies of individual files that
were replaced or deleted.
"""

FILES_PREFIX = "app-storage/files"
"""The key prefix, in the private bucket, under which each FileStore has its folder."""

MAX_FILE_PATH_LENGTH = 512
"""The maximum length, in characters, of a file's path within its FileStore."""
