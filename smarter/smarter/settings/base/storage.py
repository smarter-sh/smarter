"""File storage settings: media on AWS S3 or the local file system, AWS credentials, and static files."""

from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

from .core import BASE_DIR, PROJECT_ROOT

logger = logging.getSmarterLogger(__name__)


# -------------------------------
# Django storages settings for AWS S3
# -------------------------------
# See https://django-storages.readthedocs.io/en/latest/backends/amazon
if smarter_settings.aws_is_configured:
    STORAGES: dict[str, SmarterDictType] = {
        "default": {
            "BACKEND": "storages.backends.s3.S3Storage",
            "OPTIONS": {
                "access_key": (
                    smarter_settings.aws_access_key_id.get_secret_value()
                    if (
                        smarter_settings.aws_access_key_id
                        and getattr(smarter_settings.aws_access_key_id, "_secret_value", None) is not None
                    )
                    else None
                ),
                "secret_key": (
                    smarter_settings.aws_secret_access_key.get_secret_value()
                    if (
                        smarter_settings.aws_secret_access_key
                        and getattr(smarter_settings.aws_secret_access_key, "_secret_value", None) is not None
                    )
                    else None
                ),
                "bucket_name": smarter_settings.aws_s3_bucket_name,
                "region_name": smarter_settings.aws_region,
                "default_acl": "public-read",
                "querystring_auth": False,
                "custom_domain": smarter_settings.environment_cdn_domain,
            },
        }
    }
else:
    STORAGES = {
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
            "OPTIONS": {
                "location": "/home/smarter_user/data/media",
            },
        }
    }
STORAGES["staticfiles"] = {
    "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
    "OPTIONS": {},
}
"""
The Django storages configuration for Smarter.

Uses AWS S3 if AWS is configured,
otherwise uses local filesystem storage.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#std:setting-STORAGES
"""

AWS_ACCESS_KEY_ID = (
    smarter_settings.aws_access_key_id.get_secret_value()
    if (
        smarter_settings.aws_access_key_id
        and getattr(smarter_settings.aws_access_key_id, "_secret_value", None) is not None
    )
    else None
)
"""
Supplemental setting for configuring AWS support.

The AWS access key ID
is retrieved and validated in smarter_settings.

For production deployments the chain of custody should be:

GitHub Secrets -> GitHub Actions -> environment variable -> smarter_settings -> Django AWS_ACCESS_KEY_ID.

See: smarter_settings.aws_access_key_id
"""

AWS_SECRET_ACCESS_KEY = (
    smarter_settings.aws_secret_access_key.get_secret_value()
    if (
        smarter_settings.aws_secret_access_key
        and getattr(smarter_settings.aws_secret_access_key, "_secret_value", None) is not None
    )
    else None
)
"""
Supplemental setting for configuring AWS support.

The AWS secret access key
is retrieved and validated in smarter_settings.

For production deployments the chain of custody should be:

GitHub Secrets -> GitHub Actions -> environment variable -> smarter_settings -> Django AWS_SECRET_ACCESS_KEY.

See: smarter_settings.aws_secret_access_key
"""

AWS_STORAGE_BUCKET_NAME = smarter_settings.aws_s3_bucket_name
"""
Supplemental setting for configuring AWS S3 storage support.

The S3 bucket name
is derived in smarter_settings.

See:

    - smarter_settings.aws_s3_bucket_name
"""

AWS_S3_REGION_NAME = smarter_settings.aws_region
"""
Supplemental setting for configuring AWS support.

The AWS region is
retrieved and validated in smarter_settings.

See:

    - smarter_settings.aws_region
"""

AWS_QUERYSTRING_AUTH = False  # disable querystring auth for public files
"""
Supplemental setting for configuring AWS S3 storage support.

Disables
querystring authentication for public files in favor of public-read ACL
that is configured in the Smarter Terraform scripts.

See:

- https://django-storages.readthedocs.io/en/latest/backends/amazon/#querystring-auth
- https://github.com/smarter-sh/smarter-infrastructure
"""

# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/6.0/howto/static-files/
STATIC_URL = "/static/"
"""
The URL prefix for static files in Smarter.

Default is '/static/'. This values needs to
be consistent with the STATICFILES_DIRS and STATIC_ROOT settings, and also
needs to consider how the Dockerfile file system is structured for serving static files.

Do not change this value unless you know what you are doing.

See:

- https://docs.djangoproject.com/en/6.0/ref/settings/#static-url
- https://github.com/smarter-sh/smarter/blob/main/Dockerfile
"""

STATIC_ROOT = PROJECT_ROOT / "staticfiles"
"""
The absolute file system path to the directory where static files will be collected.

This is set to the 'staticfiles' directory in the project root. This directory
is used by the 'collectstatic' management command to gather all static files
from the various Django apps and store them in a single location for serving.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#static-root
"""

if smarter_settings.platform_static_files_on_cdn:
    if smarter_settings.aws_is_configured:
        STORAGES["staticfiles"] = {
            "BACKEND": "smarter.lib.django.static_storage.SmarterStaticFilesStorage",
            "OPTIONS": {**STORAGES["default"]["OPTIONS"], "location": "static"},
        }
        cdn_url = smarter_settings.environment_cdn_url.rstrip("/")
        STATIC_URL = f"{cdn_url}/static/"
    else:
        logger.warning(
            "SMARTER_PLATFORM_STATIC_FILES_ON_CDN is on, but AWS is not configured: the server serves the static files.",
        )
"""
While ``SMARTER_PLATFORM_STATIC_FILES_ON_CDN`` is on, the static files are on the environment's S3 bucket, under ``static/``,
and ``STATIC_URL`` is its CDN's, e.g. ``https://cdn.platform.example.com/static/``.
``initialize_platform`` uploads them on each deployment. Pages, cookies and the api stay on the platform's
own host. See :mod:`smarter.lib.django.static_storage` and :doc:`ADR-035 </adr/035-single-page-app>`.
"""

STATICFILES_DIRS = [BASE_DIR / "static"]
"""
A list of directories where Django will also look for static files, in addition.

to each app's 'static' subdirectory. This is set to the 'static' directory
in the BASE_DIR. This allows for global static files that are not tied to
a specific app.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#staticfiles-dirs
"""

WHITENOISE_MAX_AGE = 31536000  # 1 year in seconds
