"""The data export's api models: what the web console's Download My Data dialog reads."""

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
    """Base class of the data export's api models, whose JSON is camelCase."""

    model_config = ConfigDict(
        extra="forbid",
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
    )


class DataExportStatusResponse(DataExportModel):
    """A data export's progress, as the web console's Download My Data dialog reads it."""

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
    """What the Download My Data dialog tells the user before they start: where the link goes, and the limits."""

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
"""The models whose JSON Schemas the Smarter api's OpenAPI document includes."""


__all__ = [
    "DATA_EXPORT_API_MODELS",
    "DataExportModel",
    "DataExportOverviewResponse",
    "DataExportStatusResponse",
]
