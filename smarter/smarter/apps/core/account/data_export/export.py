"""
Creates a data export: a zip file of the manifests of every resource that a user owns, with a link sent by email.

A user can take their data out of Smarter, or recreate it on another platform, because every resource can be written as
a manifest. Download My Data in the user menu starts an export with
:func:`smarter.apps.core.account.tasks.queue.queue_create_data_export`. A Celery task then calls
:func:`run_data_export`.

**How it works**

:func:`run_data_export` records each of these steps in the export's
:class:`~smarter.apps.core.account.models.DataExport`, from which the web console shows the progress:

1. **inventory**: find the resources that the user owns, in every account that they belong to, from every list of the
   web console (:func:`smarter.apps.core.account.api.web.listview.registry.listview_registry`).
2. **manifests**: write the manifest of each resource, as ``smarter describe`` returns it, to ``<account
   number>/<kind>/<name>.yaml``.
3. **archive**: put the manifests and a README into one zip file.
4. **upload**: save the zip file to the environment's private storage
   (:data:`~smarter.apps.core.infrastructure.services.infrastructure` ``.storage``).
5. **email**: send the user a link to the zip file, which expires after :data:`DATA_EXPORT_LINK_SECONDS`.

**Rules**

- The value of a Secret is redacted, because anybody who has the link can download the file.
- A resource without a manifest doesn't stop the export. The README lists it.
- Any other failure ends the export, and is recorded in it instead of raised.
- The zip file is temporary. :func:`delete_expired_data_exports` deletes it once the link has expired, and private
  storage deletes any file after a day.
"""

import io
import zipfile
from dataclasses import dataclass
from datetime import timedelta
from typing import Optional

from django.conf import settings
from django.db import models
from django.template.loader import render_to_string
from django.utils import timezone, translation
from django.utils.text import slugify
from django.utils.translation import gettext as _

from smarter.apps.core.account.api.web.listview import listview_registry
from smarter.apps.core.account.models import (
    DataExport,
    DataExportStatus,
    DataExportStep,
    User,
    UserProfile,
    welcome_email_context,
)
from smarter.apps.core.account.signals import data_export_failed, data_export_succeeded
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.apps.core.platform import services
from smarter.common.enum import SmarterResourceOwnershipFilterEnum
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.parsing import manifest_to_yaml
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

DATA_EXPORT_LINK_SECONDS = 60 * 60
"""
How long the emailed link to a data export works, in seconds: one hour.

It can't be longer. A presigned url stops working when the credentials that signed it expire, and the worker's are the
temporary credentials of its IAM role, which last an hour (issue #1102). The storage service signs with newly fetched
credentials, so that the link works for the whole hour.
"""

DATA_EXPORTS_PER_DAY = 5
"""The number of data exports that a user may start in 24 hours.

Further ones are refused.
"""

STORAGE_PREFIX = "data-exports"
"""The folder of private storage that contains the zip files, each at ``<user id>/<export id>/<name>.zip``."""

EMAIL_TEMPLATE_PATH = "account/email/data-export.html"
"""The path of the Django template from which the email with the download link is rendered."""

SECRET_KIND = "Secret"
"""The SAM kind whose manifests are changed by :func:`redact_secret` before they are exported."""

REDACTED_SECRET_VALUE = "<redacted: set the value again before you apply this manifest>"
"""The text that replaces a Secret's value in its exported manifest, and reminds the user to set the value again."""

MANIFEST_PROGRESS_INTERVAL = 10
"""The number of manifests after which an export's counts are saved again, so that the web console can show progress."""


class DataExportStartRefusedError(Exception):
    """
    Raised when a user may not start a data export now.

    :func:`smarter.apps.core.account.tasks.queue.queue_create_data_export` raises it if the user has no email address to
    which the link could be sent, or has already started :data:`DATA_EXPORTS_PER_DAY` exports in the last 24 hours. The
    message is translated and explains the reason to the user. The web console's api and the REST api return it with
    HTTP 429.
    """


@dataclass
class ExportResource:
    """
    A resource whose manifest is to be written to a file: the row, its SAM kind, and the account in which it is filed.

    :func:`owned_resources` creates one for each resource of a data export, and :func:`manifest_file` converts it to an
    :class:`ExportFile`. The Django admin's action that exports selected resources as manifests uses the same two
    classes. :meth:`for_instance` is the usual way to create one, because it finds the account number of the resource's
    owner.
    """

    kind: str
    """The resource's SAM kind, e.g. ``Guardrail``."""

    instance: models.Model
    """The resource's Django model instance."""

    account_number: str
    """
    The account number of the resource's owner, e.g. ``3141-5926-5359``.

    It is the resource's folder in the zip file.
    """

    @property
    def name(self) -> str:
        """Return the resource's name, or an empty string if it has none."""
        return str(getattr(self.instance, "name", "") or "")

    @classmethod
    def for_instance(cls, kind: str, instance: models.Model) -> "ExportResource":
        """
        Return the ``ExportResource`` of a row, filed under the account of its owner.

        :param kind: The resource's SAM kind, e.g. ``Guardrail``.
        :param instance: The resource's Django model instance.
        :returns: The ``ExportResource``. If the resource has no owner, its folder is ``account``.
        """
        user_profile = getattr(instance, "user_profile", None)
        account = getattr(user_profile, "account", None)
        account_number = getattr(account, "account_number", "")
        if not account_number:
            account_number = "account"
        return cls(kind=kind, instance=instance, account_number=str(account_number))


@dataclass
class ExportFile:
    """
    A text file that is ready to be added to a zip file: its path and its content.

    :func:`manifest_file` creates one for each manifest, and :func:`run_data_export` creates one for the README.
    :func:`zip_files` writes them to the archive. The files exist only in memory.
    """

    path: str
    """The file's path within the zip file's top folder, e.g. ``3141-5926-5359/Guardrail/pii_redaction.yaml``."""

    content: str
    """The file's text, which is YAML for a manifest and Markdown for the README."""


# ------------------------------------------------------------------------------
# starting an export
# ------------------------------------------------------------------------------
def latest_data_export(user: User) -> Optional[DataExport]:
    """
    Return the user's most recent data export.

    :param user: The user.
    :returns: The export, or None if they never started one.
    """
    return DataExport.objects.filter(user=user).order_by("-created_at", "-pk").first()


def exports_started_today(user: User) -> int:
    """
    Return how many data exports the user started in the last 24 hours.

    :param user: The user.
    :returns: The number.
    """
    since = timezone.now() - timedelta(days=1)
    return DataExport.objects.filter(user=user, created_at__gte=since).count()


# ------------------------------------------------------------------------------
# the steps
# ------------------------------------------------------------------------------
def update_export(export: DataExport, **fields) -> None:
    """
    Save some of the fields of an export, so that the web console can show its progress.

    :param export: The export.
    :param fields: The fields' new values, e.g. ``step=DataExportStep.ARCHIVE``.
    """
    for name, value in fields.items():
        setattr(export, name, value)
    field_names = list(fields.keys())
    field_names.append("updated_at")
    export.save(update_fields=field_names)


def owned_resources(user: User) -> list[ExportResource]:
    """
    Return every resource that a user owns, in every account that they belong to.

    The resources come from every list of the web console, with each list's own queryset, so the export contains what
    the lists show as the user's own. A resource that appears in two lists is included once. One without a SAM kind is
    left out, and a warning is logged.

    :param user: The user.
    :returns: The resources, grouped by list, in the order of each list.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.core.platform.sam.kinds import kind_of_instance

    resources: list[ExportResource] = []
    seen: set[tuple[str, int]] = set()
    for entry in listview_registry():
        queryset = entry.view_class.get_queryset(user, SmarterResourceOwnershipFilterEnum.OWNED)
        for instance in queryset:
            identity = (instance._meta.label, instance.pk)  # pylint: disable=protected-access
            if identity in seen:
                continue
            seen.add(identity)
            kind = kind_of_instance(instance)
            if not kind:
                logger.warning(
                    "%s %s has no kind, and is left out",
                    entry.label,
                    instance.pk,
                )
                continue
            resources.append(ExportResource.for_instance(kind, instance))
    return resources


def redact_secret(data: SmarterDictType) -> SmarterDictType:
    """
    Replace the value in a Secret's manifest with :data:`REDACTED_SECRET_VALUE`.

    :param data: A Secret's manifest.
    :returns: The same manifest, changed in place.
    """
    spec = data.get("spec")
    if not isinstance(spec, dict):
        return data
    config = spec.get("config")
    if not isinstance(config, dict):
        return data
    if "value" in config:
        config["value"] = REDACTED_SECRET_VALUE
    return data


def manifest_path(resource: ExportResource, taken: set[str]) -> str:
    """
    Return the path of a resource's manifest in the zip file, ``<account number>/<kind>/<name>.yaml``.

    The names of two resources can differ only in characters that a file name can't contain. If the path is already
    taken, the resource's id is added to it.

    :param resource: The resource.
    :param taken: The paths used so far, to which this path is added.
    :returns: The path.
    """
    file_name = slugify(resource.name).replace("-", "_") or "unnamed"
    path = f"{resource.account_number}/{resource.kind}/{file_name}.yaml"
    if path in taken:
        path = f"{resource.account_number}/{resource.kind}/{file_name}_{resource.instance.pk}.yaml"
    taken.add(path)
    return path


def manifest_file(resource: ExportResource, reader: User, taken: set[str]) -> tuple[Optional[ExportFile], str]:
    """
    Return a resource's manifest as a YAML file, as ``smarter describe`` prints it, with the value of a Secret redacted.

    :param resource: The resource.
    :param reader: The user who exports it, as whom a resource without an owner is read.
    :param taken: The paths used so far, to which the file's path is added.
    :returns: The file and an empty string; or, if the resource has no manifest, None and a line that names the resource
        and the reason.
    """
    # the dashboard builds a resource's manifest: see smarter.apps.core.platform.services.
    data, error = services.manifest_data(resource.kind, resource.instance, reader=reader)
    if data is None:
        failure = f"{resource.account_number} {resource.kind} {resource.name}: {error}"
        return None, failure
    if resource.kind == SECRET_KIND:
        data = redact_secret(data)
    path = manifest_path(resource, taken)
    exported = ExportFile(path=path, content=manifest_to_yaml(data))
    return exported, ""


def write_manifests(export: DataExport, resources: list[ExportResource]) -> tuple[list[ExportFile], list[str]]:
    """
    Return the manifests of the resources as YAML files, and a line for each resource that has none.

    :param export: The export, whose counts are updated as the manifests are written.
    :param resources: The resources.
    :returns: The files, and the lines that name each resource without a manifest and the reason.
    """
    files: list[ExportFile] = []
    failures: list[str] = []
    taken: set[str] = set()
    for resource in resources:
        exported, error = manifest_file(resource, reader=export.user, taken=taken)
        if exported is None:
            failures.append(error)
        else:
            files.append(exported)
        done = len(files) + len(failures)
        if done % MANIFEST_PROGRESS_INTERVAL == 0:
            update_export(export, manifest_count=len(files), failed_count=len(failures))
    update_export(export, manifest_count=len(files), failed_count=len(failures))
    return files, failures


def readme(export: DataExport, files: list[ExportFile], failures: list[str]) -> str:
    """
    Return the README of the zip file, which explains its content and how to use it.

    :param export: The export.
    :param files: The manifests.
    :param failures: The lines that name each resource without a manifest and the reason.
    :returns: The README's text, in Markdown.
    """
    lines = [
        "# Your Smarter data",
        "",
        f"Exported for {export.user.username} on {timezone.now().strftime('%Y-%m-%d %H:%M UTC')}.",
        "",
        f"This archive holds {len(files)} manifests, one for each resource that you own, in every account",
        "that you belong to. Each is a Smarter Application Manifest (SAM), in YAML, as `smarter describe`",
        "prints it, at `<account number>/<kind>/<name>.yaml`.",
        "",
        "To create a resource again, on this platform or another, apply its manifest:",
        "",
        "    smarter apply -f <account number>/<kind>/<name>.yaml",
        "",
        "Secrets' values are redacted, because this archive is shared by a link in an email. Set each",
        "Secret's `spec.config.value` before you apply its manifest.",
        "",
        "## Contents",
        "",
    ]
    for exported in files:
        lines.append(f"- {exported.path}")
    if failures:
        lines.append("")
        lines.append("## Resources that could not be exported")
        lines.append("")
        for failure in failures:
            lines.append(f"- {failure}")
    lines.append("")
    text = "\n".join(lines)
    return text


def zip_files(files: list[ExportFile], folder: str) -> bytes:
    """
    Return the content of a zip file that contains the given files in one top folder.

    :param files: The files.
    :param folder: The name of the top folder, e.g. ``smarter-data-jdoe-20261108``.
    :returns: The zip file's content.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        for exported in files:
            archive.writestr(f"{folder}/{exported.path}", exported.content)
    return buffer.getvalue()


def archive_name(export: DataExport) -> str:
    """
    Return the name of an export's zip file, without ``.zip``, which is also the name of its top folder.

    :param export: The export.
    :returns: The name, e.g. ``smarter-data-jdoe-20261108``. It contains the username and today's date.
    """
    username = slugify(export.user.username) or "user"
    date = timezone.now().strftime("%Y%m%d")
    return f"smarter-data-{username}-{date}"


def send_data_export_email(export: DataExport, url: str) -> bool:
    """
    Email a user the link to their data export, in their preferred language.

    Anybody who has the link can download the file, so the administrator receives no blind copy.

    :param export: The export, whose counts and size the email states.
    :param url: The link.
    :returns: True if the email was sent.
    """
    user = export.user
    context = welcome_email_context(first_name=user.first_name or "")
    context["data_export"] = {
        "url": url,
        "manifest_count": export.manifest_count,
        "failed_count": export.failed_count,
        "size": f"{export.size_bytes / 1024:,.1f} KB",
        "hours": DATA_EXPORT_LINK_SECONDS // 3600,
    }
    language = settings.LANGUAGE_CODE
    user_profile = UserProfile.objects.filter(user=user).order_by("-pk").first()
    if user_profile is not None and user_profile.language:
        language = user_profile.language
    with translation.override(language):
        body = render_to_string(EMAIL_TEMPLATE_PATH, context)
        subject = _("Your Smarter data is ready to download")
    return infrastructure.email.send_email(subject=subject, body=body, to=user.email, html=True, bcc_admin=False)


def run_data_export(export_id: int) -> DataExport:
    """
    Create a data export, step by step, and record each step in its row.

    A failure is recorded in the export with its reason, and the ``data_export_failed`` signal is sent. It isn't raised,
    because the export must not be retried: the user can start another. An export that is already finished is returned
    unchanged.

    :param export_id: The export's id.
    :returns: The export.
    :raises DataExport.DoesNotExist: If the export does not exist.
    """
    export = DataExport.objects.select_related("user").get(pk=export_id)
    if export.is_finished:
        logger.warning("export %s already finished", export_id)
        return export
    try:
        update_export(export, status=DataExportStatus.RUNNING, step=DataExportStep.INVENTORY)
        resources = owned_resources(export.user)
        update_export(export, resource_count=len(resources), step=DataExportStep.MANIFESTS)

        files, failures = write_manifests(export, resources)

        update_export(export, step=DataExportStep.ARCHIVE)
        name = archive_name(export)
        readme_file = ExportFile(path="README.md", content=readme(export, files, failures))
        content = zip_files([readme_file] + files, folder=name)

        update_export(export, step=DataExportStep.UPLOAD, size_bytes=len(content))
        key = f"{STORAGE_PREFIX}/{export.user.pk}/{export.pk}/{name}.zip"
        storage = infrastructure.storage
        storage.put_object(key, content, content_type="application/zip")
        url = storage.presigned_url(key, expires_in=DATA_EXPORT_LINK_SECONDS, filename=f"{name}.zip")
        expires_at = timezone.now() + timedelta(seconds=DATA_EXPORT_LINK_SECONDS)
        update_export(export, step=DataExportStep.EMAIL, object_key=key, expires_at=expires_at)

        if not send_data_export_email(export, url):
            raise RuntimeError(_("The email with your download link could not be sent."))
    # every failure ends the export, which the user sees in the dialog. pylint: disable=broad-exception-caught
    except Exception as e:
        update_export(export, status=DataExportStatus.FAILED, error=str(e), completed_at=timezone.now())
        data_export_failed.send(sender=DataExport, export=export, error=str(e))
        return export

    update_export(export, status=DataExportStatus.SUCCEEDED, step=DataExportStep.DONE, completed_at=timezone.now())
    data_export_succeeded.send(sender=DataExport, export=export)
    return export


# ------------------------------------------------------------------------------
# cleaning up
# ------------------------------------------------------------------------------
def delete_expired_data_exports() -> int:
    """
    Delete the zip files of the data exports whose links have expired.

    The rows of the exports are kept, without their files, as a record of who exported their data and when. If a file
    can't be deleted, the error is logged and the others are still deleted. Private storage also deletes each file a day
    after it was saved.

    :returns: The number of zip files deleted.
    """
    expired = DataExport.objects.filter(expires_at__lte=timezone.now()).exclude(object_key="")
    deleted = 0
    for export in expired:
        try:
            infrastructure.storage.delete_object(export.object_key)
        # one failure must not keep the others' files. pylint: disable=broad-exception-caught
        except Exception as e:
            logger.error("export %s: %s", export.pk, e)
            continue
        update_export(export, object_key="")
        deleted += 1
    return deleted


__all__ = [
    "DATA_EXPORTS_PER_DAY",
    "DATA_EXPORT_LINK_SECONDS",
    "DataExportStartRefusedError",
    "ExportFile",
    "ExportResource",
    "delete_expired_data_exports",
    "latest_data_export",
    "owned_resources",
    "run_data_export",
]
