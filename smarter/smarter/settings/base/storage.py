"""
File storage settings: where media files and static files are stored, and the urls from which they are served.

Media files are those that the platform or its users create, e.g. the profile images of users. They are in the
environment's S3 bucket if AWS is configured, and otherwise on the local disk.

Static files are the JavaScript, CSS and images of the web console. ``manage.py collectstatic`` copies them from
:data:`STATICFILES_DIRS` and the apps to :data:`STATIC_ROOT`, from which the web server itself serves them. If
``SMARTER_PLATFORM_STATIC_FILES_ON_CDN`` is on, it uploads them to the bucket instead, and the CDN serves them.
"""

from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

from .core import BASE_DIR, PROJECT_ROOT

logger = logging.getSmarterLogger(__name__)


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
    """
    The storages of media files (``default``) and static files (``staticfiles``).

    Media files are in the environment's S3 bucket if AWS is configured. They are public and served by the CDN, whose
    domain is in ``custom_domain``. Without AWS, they are in a directory of the container.

    The web server serves the static files, compressed. If ``SMARTER_PLATFORM_STATIC_FILES_ON_CDN`` is on, the entry
    ``staticfiles`` is replaced below, so that ``collectstatic`` uploads them to the bucket.

    See: https://docs.djangoproject.com/en/6.0/ref/settings/#storages
    """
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

AWS_ACCESS_KEY_ID = (
    smarter_settings.aws_access_key_id.get_secret_value()
    if (
        smarter_settings.aws_access_key_id
        and getattr(smarter_settings.aws_access_key_id, "_secret_value", None) is not None
    )
    else None
)
"""
The AWS access key id, from ``smarter_settings.aws_access_key_id``.

The ``AWS_*`` settings are the defaults of django-storages. The options in :data:`STORAGES` take precedence over them.
Code that calls AWS uses the infrastructure services instead. See :mod:`smarter.apps.core.infrastructure`.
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
The AWS secret access key, from ``smarter_settings.aws_secret_access_key``.

It is a credential and must not be logged. See :data:`AWS_ACCESS_KEY_ID`.
"""

AWS_STORAGE_BUCKET_NAME = smarter_settings.aws_s3_bucket_name
"""
The name of the environment's S3 bucket, from ``smarter_settings.aws_s3_bucket_name``.

See :data:`AWS_ACCESS_KEY_ID`.
"""

AWS_S3_REGION_NAME = smarter_settings.aws_region
"""
The AWS region of the bucket, from ``smarter_settings.aws_region``.

See :data:`AWS_ACCESS_KEY_ID`.
"""

AWS_QUERYSTRING_AUTH = False
"""
Omit the signature from the urls of files, because the files in the bucket are public.

A signed url would expire. Never store confidential files with this storage.

See: https://django-storages.readthedocs.io/en/latest/backends/amazon-S3.html
"""

STATIC_URL = "/static/"
"""
The url of the static files.

If ``SMARTER_PLATFORM_STATIC_FILES_ON_CDN`` is on and AWS is configured, it is replaced below with that of the CDN, e.g.
``https://cdn.platform.example.com/static/``. ``manage.py initialize_platform`` uploads the files on each deployment.
The pages, the cookies and the api remain on the platform's own host. See :mod:`smarter.lib.django.static_storage` and
:doc:`ADR-035 </adr/035-single-page-app>`.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#static-url
"""

STATIC_ROOT = PROJECT_ROOT / "staticfiles"
"""
The directory to which ``manage.py collectstatic`` copies the static files, and from which the web server serves them.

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

STATICFILES_DIRS = [BASE_DIR / "static"]
"""
The directories with static files that belong to no app, in addition to the ``static`` folder of each app.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#staticfiles-dirs
"""

WHITENOISE_MAX_AGE = 31536000
"""
The time, in seconds, for which browsers cache a static file that the web server serves (one year).

See: https://whitenoise.readthedocs.io/en/stable/django.html#WHITENOISE_MAX_AGE
"""
