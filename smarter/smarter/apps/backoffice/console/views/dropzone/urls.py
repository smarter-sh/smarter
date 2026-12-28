"""
URL configuration of the Manifest Drop Zone page.

The page is registered only if ``smarter_settings.app_console_manifest_dropzone_enable`` is set when Django starts.
Otherwise there are no url patterns, and a message is logged that names the environment variable that enables it,
``SMARTER_APP_CONSOLE_MANIFEST_DROPZONE_ENABLE``.
"""

from django.urls import path

from smarter.common.conf import smarter_settings
from smarter.common.mixins.helper_mixin import SmarterReadyState
from smarter.lib import logging

from .const import namespace
from .names import DropzoneReverseNames
from .view import DropzoneView

app_name = namespace
logger = logging.getSmarterLogger(__name__)


urlpatterns = []

if smarter_settings.app_console_manifest_dropzone_enable:
    urlpatterns = [
        path("", DropzoneView.as_view(), name=DropzoneReverseNames.dropzone),
    ]
    logger.debug(
        "%s app dropzone url endpoint is %s. Set env 'SMARTER_APP_CONSOLE_MANIFEST_DROPZONE_ENABLE' to 'false' to disable.",
        app_name,
        SmarterReadyState.READY,
    )
else:
    logger.info(
        "%s app dropzone url endpoint is %s. Set env 'SMARTER_APP_CONSOLE_MANIFEST_DROPZONE_ENABLE' to 'true' to enable.",
        app_name,
        SmarterReadyState.NOT_READY,
    )
