"""
The api models of data exports, which describe a user's exports and the progress of each.

The web console's Download My Data dialog and the REST api's ``/api/v1/accounts/data-exports/`` return them. A client
reads a :class:`DataExportOverviewResponse` before it starts an export, and then requests the
:class:`DataExportStatusResponse` repeatedly until the export is finished.

The models are published in the api's OpenAPI document. They never contain the download link, which is sent only by
email.
"""

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from smarter.apps.core.account.models import DataExport, User

from .export import (
    DATA_EXPORT_LINK_SECONDS,
    DATA_EXPORTS_PER_DAY,
    exports_started_today,
    latest_data_export,
)


class DataExportModel(BaseModel):
    """
    The base class of the data export models, which defines how they are written as JSON.

    - JSON names are camelCase, e.g. ``manifestCount``, although the Python fields are snake_case, e.g.
      ``manifest_count``. A model can be created with either.
    - Extra fields are forbidden, so clients can rely on the schema.

    The class has no fields of its own, and no response consists of it alone.
    """

    model_config = ConfigDict(
        extra="forbid",
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
    )


class DataExportStatusResponse(DataExportModel):
    """
    The progress and result of one data export, which contains the manifests of every resource that a user owns.

    The api returns it when an export is started, and for each later request for that export. An export runs in the
    background, so a client requests it repeatedly until ``status`` is ``succeeded`` or ``failed``. The response doesn't
    contain the download link, because the link is emailed to the user.

    **Fields**

    - ``id``: identifies the export in later requests.
    - ``status``: ``queued``, ``running``, ``succeeded`` or ``failed``.
    - ``step``: what the export is doing. The steps are, in order: ``queued``, ``inventory`` (finding the user's
      resources), ``manifests`` (writing the manifests), ``archive`` (creating the zip file), ``upload`` (saving it to
      private storage), ``email`` (sending the link) and ``done``. If the export fails, ``step`` is the step that
      failed.
    - ``resourceCount``: how many resources the user owns. It is 0 until the ``inventory`` step is complete.
    - ``manifestCount`` and ``failedCount``: how many manifests have been written, and how many resources have none. A
      resource without a manifest doesn't make the export fail. The zip file's README lists it.
    - ``sizeBytes``: the size of the zip file, or 0 until it exists.
    - ``email``: the address to which the link is sent.
    - ``createdAt``: when the export was started.
    - ``expiresAt``: when the link stops working, or null until the file has been saved.
    - ``error``: the reason why the export failed, or an empty string. The user can start another export.
    """

    id: int = Field(..., description="The export's id.")
    status: Literal["queued", "running", "succeeded", "failed"] = Field(..., description="Where the export is.")
    step: Literal["queued", "inventory", "manifests", "archive", "upload", "email", "done"] = Field(
        ..., description="The step that the export is on."
    )
    resource_count: int = Field(default=0, ge=0, description="How many resources the user owns.")
    manifest_count: int = Field(default=0, ge=0, description="How many manifests have been written so far.")
    failed_count: int = Field(default=0, ge=0, description="How many resources had no manifest.")
    size_bytes: int = Field(default=0, ge=0, description="The size of the zip file.")
    email: str = Field(default="", description="The address that the link is emailed to.")
    created_at: str = Field(
        ...,
        description="When the export was started, in ISO 8601.",
        json_schema_extra={"format": "date-time"},
    )
    expires_at: Optional[str] = Field(
        default=None,
        description="When the emailed link expires, in ISO 8601.",
        json_schema_extra={"format": "date-time"},
    )
    error: str = Field(default="", description="Why the export failed, or an empty string.")

    @classmethod
    def from_model(cls, export: DataExport) -> "DataExportStatusResponse":
        """
        Return the progress of an export.

        :param export: The export.
        :returns: Its progress.
        :raises ValueError: If the export has not been saved, so that it has no ``created_at``.
        """
        expires_at = None
        if export.expires_at is not None:
            expires_at = export.expires_at.isoformat()
        email = str(export.user.email or "")
        if export.created_at is None:
            raise ValueError(f"DataExport {export.pk} has not been saved, so it has no created_at.")
        return cls(
            id=export.pk,
            status=export.status,  # type: ignore[arg-type]
            step=export.step,  # type: ignore[arg-type]
            resource_count=export.resource_count,
            manifest_count=export.manifest_count,
            failed_count=export.failed_count,
            size_bytes=export.size_bytes,
            email=email,
            created_at=export.created_at.isoformat(),
            expires_at=expires_at,
            error=export.error,
        )


class DataExportOverviewResponse(DataExportModel):
    """
    What a user needs to know before they start a data export: where the link is sent, and the limits.

    The api returns it for the user who sent the request. The web console's Download My Data dialog displays it when the
    user opens the dialog. If ``latest`` is still in progress, the dialog can show its progress instead of offering a
    new export.

    **Fields**

    - ``email``: the address to which the download link is sent. It is empty if the user has no email address, and an
      export can't be started then.
    - ``linkHours``: how many hours the link works after it is sent.
    - ``exportsPerDay``: how many exports a user may start in 24 hours.
    - ``exportsLeftToday``: how many of them the user may still start now. The 24 hours are counted back from the
      current time, not from midnight.
    - ``latest``: the user's most recent export, whatever its status, or null if there is none.
    """

    email: str = Field(default="", description="The address that the link is emailed to, or empty if there is none.")
    link_hours: int = Field(..., ge=1, description="How many hours the emailed link works.")
    exports_per_day: int = Field(..., ge=1, description="The most exports that a user may start in 24 hours.")
    exports_left_today: int = Field(..., ge=0, description="How many more the user may start now.")
    latest: Optional[DataExportStatusResponse] = Field(
        default=None, description="The user's most recent export, or None if they never started one."
    )

    @classmethod
    def for_user(cls, user: User) -> "DataExportOverviewResponse":
        """
        Return the overview of a user's data exports.

        :param user: The user.
        :returns: The overview.
        """
        latest = latest_data_export(user)
        latest_status = None
        if latest is not None:
            latest_status = DataExportStatusResponse.from_model(latest)
        exports_left = DATA_EXPORTS_PER_DAY - exports_started_today(user)
        return cls(
            email=str(user.email or ""),
            link_hours=DATA_EXPORT_LINK_SECONDS // 3600,
            exports_per_day=DATA_EXPORTS_PER_DAY,
            exports_left_today=max(exports_left, 0),
            latest=latest_status,
        )


DATA_EXPORT_API_MODELS = (DataExportOverviewResponse, DataExportStatusResponse)
"""The models whose JSON Schemas are published in the OpenAPI document of the Smarter api."""


__all__ = [
    "DATA_EXPORT_API_MODELS",
    "DataExportModel",
    "DataExportOverviewResponse",
    "DataExportStatusResponse",
]
