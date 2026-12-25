"""Constants for the storage app."""

from pathlib import Path

from django.utils.translation import gettext_noop

namespace = "storage"
presentation_app_name = gettext_noop("Storage")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""

PROCEDURES_PATH = Path(__file__).parent / "data" / "app-databases.sql"
"""The stored procedures that manage the apps' databases."""

PROCEDURES_DATABASE = "smarter_app_storage"
"""The database that holds the stored procedures, and nothing else."""

STORAGE_ACCOUNT = "smarter_app_storage"
"""The database account that Smarter calls the stored procedures as, and the name of the Secret with its password."""

GRANTED_PROCEDURES = (
    "create_app_database",
    "open_app_database",
    "close_app_database",
    "drop_app_database",
    "app_database_sizes",
)
"""The procedures that :data:`STORAGE_ACCOUNT` may call.

It may not call the helpers that they call themselves.
"""

APP_DATABASE_PREFIX = "app_"
"""How the name of every app's database begins, which the stored procedures check too."""

TASK_NAME_PREFIX = "smarter.apps.storage.tasks"
"""The prefix of the Celery names of the app's tasks, e.g. ``smarter.apps.storage.tasks.provision_database``."""

MEGABYTE = 1024 * 1024
"""The bytes of a megabyte, in which a manifest gives a limit."""

WARNING_PERCENT = 80
"""How full, in percent of its limit, a database or a file store is when its owner is warned."""

FIRST_NOTICE_DAYS = 30
"""How many days before a deletion its owner is first told."""

FINAL_NOTICE_DAYS = 7
"""How many days before a deletion its owner is told for the last time.

Nothing is deleted sooner after it, whatever the manifest's date.
"""

MIN_UNUSED_DAYS = 60
"""The fewest days without use after which a manifest may have data deleted.

It leaves a month between the last use and the first notice.
"""

FINAL_BACKUP_DAYS = 30
"""How many days the final backup of deleted storage is kept.

The bucket's lifecycle rule for :data:`DELETED_PREFIX` deletes it.
"""

BACKUP_PREFIX = "app-storage/backups"
"""Where the private bucket holds the nightly backups of the apps' databases, and those that precede a script."""

DELETED_PREFIX = "app-storage/deleted"
"""Where the private bucket holds the final backups of deleted databases, and the files of deleted file stores."""

FILES_PREFIX = "app-storage/files"
"""Where the private bucket holds the folder of each FileStore."""

MAX_FILE_PATH_LENGTH = 512
"""The longest path, in characters, of a file inside its FileStore."""
