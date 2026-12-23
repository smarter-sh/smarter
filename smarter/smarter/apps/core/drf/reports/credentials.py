"""
The credentials report: the Secrets and Smarter API keys that have expired, are about to, or aren't used.

:func:`build_credentials_report` has one row per Secret and per Smarter API key, with its owner, when it was last used
and when it expires, those that need attention first. It reads neither a Secret's encrypted value nor an API key's
digest or first characters, so nothing of them can be in the report.

A Secret's last use is the last time that its value was read to be sent to the service that it is for. A few readers
don't record theirs, e.g. a Proxy, which reads its provider's key on every request. So a Secret that a resource names
(``used_by``) is never said to be unused or idle, whatever its last use.

Who sees whose credentials is :func:`~smarter.apps.core.account.reports.scope.usage_scope`'s decision: everyone's for a superuser,
their account's for its administrator, else only their own.
"""

from datetime import datetime, timedelta
from typing import Optional

from django.db.models import Count, QuerySet
from django.utils import timezone

from smarter.apps.core.account.api.web.reports.contract import (
    EXPIRING_WITHIN_DAYS,
    IDLE_AFTER_DAYS,
    CredentialRow,
    CredentialsReport,
    CredentialStatus,
    CredentialTotals,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.reports.scope import usage_scope
from smarter.apps.core.account.reports.users import visible_profiles
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.secret.models import Secret
from smarter.lib.typing import SmarterDictType

STATUS_ORDER: tuple[CredentialStatus, ...] = ("expired", "expiring", "inactive", "never_used", "idle", "ok")
"""The statuses, in the order that they are tried, and that the report lists them."""

OWNER_FIELDS = (
    "name",
    "created_at",
    "user_profile_id",
    "user_profile__user__username",
    "user_profile__user__is_active",
    "user_profile__account_id",
    "user_profile__account__company_name",
)
"""The columns that both kinds of credential have."""


def credential_status(
    now: datetime,
    expires_at: Optional[datetime],
    last_used_at: Optional[datetime],
    is_active: bool = True,
    used_by: int = 0,
) -> CredentialStatus:
    """
    A credential's status: the first of :data:`STATUS_ORDER` that applies.

    :param now: The time of the report.
    :param expires_at: When it expires, or None for never.
    :param last_used_at: When it was last used, or None for never.
    :param is_active: Whether it may be used.
    :param used_by: How many resources it is attached to.
    :returns: The status.
    """
    if expires_at is not None and expires_at <= now:
        return "expired"
    if expires_at is not None and expires_at <= now + timedelta(days=EXPIRING_WITHIN_DAYS):
        return "expiring"
    if not is_active:
        return "inactive"
    if used_by:
        return "ok"
    if last_used_at is None:
        return "never_used"
    if last_used_at < now - timedelta(days=IDLE_AFTER_DAYS):
        return "idle"
    return "ok"


def secret_uses(secret_ids: list[int]) -> dict[int, int]:
    """
    How many resources each Secret is attached to, in one query per model that has a Secret.

    :param secret_ids: The Secrets' ids.
    :returns: The count of each Secret that is attached to any.
    """
    retval: dict[int, int] = {}
    for relation in Secret._meta.related_objects:
        model_class = relation.related_model
        field_name = relation.field.name
        rows = model_class._default_manager.filter(**{f"{field_name}__in": secret_ids})  # type: ignore[union-attr]
        counts = rows.order_by().values_list(field_name).annotate(Count("pk"))
        for secret_id, count in counts:
            retval[secret_id] = retval.get(secret_id, 0) + count
    return retval


def owner_fields(row: SmarterDictType) -> SmarterDictType:
    """
    The fields of a row of the report that both kinds of credential have.

    :param row: The credential's :data:`OWNER_FIELDS`.
    :returns: The fields, by their names in :class:`~smarter.apps.core.account.api.web.reports.contract.CredentialRow`.
    """
    retval: SmarterDictType = {
        "name": row["name"] or "",
        "created_at": row["created_at"],
        "user_profile_id": row["user_profile_id"],
        "username": row["user_profile__user__username"],
        "owner_is_active": row["user_profile__user__is_active"],
        "account_id": row["user_profile__account_id"],
        "company_name": row["user_profile__account__company_name"] or "",
    }
    return retval


def secret_rows(profiles: QuerySet[UserProfile], now: datetime) -> list[CredentialRow]:
    """
    The Secrets of some users.

    :param profiles: The users' profiles.
    :param now: The time of the report.
    :returns: A row per Secret.
    """
    secrets = list(
        Secret.objects.filter(user_profile__in=profiles).values("id", "last_accessed", "expires_at", *OWNER_FIELDS)
    )
    uses = secret_uses([secret["id"] for secret in secrets])
    retval: list[CredentialRow] = []
    for secret in secrets:
        used_by = uses.get(secret["id"], 0)
        status = credential_status(now, secret["expires_at"], secret["last_accessed"], used_by=used_by)
        row = CredentialRow(
            kind="secret",
            credential_id=str(secret["id"]),
            last_used_at=secret["last_accessed"],
            expires_at=secret["expires_at"],
            used_by=used_by,
            status=status,
            **owner_fields(dict(secret)),
        )
        retval.append(row)
    return retval


def api_key_rows(profiles: QuerySet[UserProfile], now: datetime) -> list[CredentialRow]:
    """
    The Smarter API keys of some users.

    :param profiles: The users' profiles.
    :param now: The time of the report.
    :returns: A row per key.
    """
    api_keys = SmarterAuthToken.objects.filter(user_profile__in=profiles).values(
        "key_id", "last_used_at", "expiry", "is_active", *OWNER_FIELDS
    )
    retval: list[CredentialRow] = []
    for api_key in api_keys:
        status = credential_status(now, api_key["expiry"], api_key["last_used_at"], is_active=api_key["is_active"])
        row = CredentialRow(
            kind="apikey",
            credential_id=str(api_key["key_id"]),
            last_used_at=api_key["last_used_at"],
            expires_at=api_key["expiry"],
            used_by=None,
            status=status,
            **owner_fields(dict(api_key)),
        )
        retval.append(row)
    return retval


def build_credentials_report(user_profile: UserProfile, now: Optional[datetime] = None) -> CredentialsReport:
    """
    The credentials of the users whom a user may see.

    :param user_profile: The signed-in user's profile.
    :param now: The time of the report; now, by default.
    :returns: The report, its rows in the order of their statuses, then by owner and name.
    """
    now = now or timezone.now()
    scope = usage_scope(user_profile)
    profiles = visible_profiles(user_profile, scope)
    secrets = secret_rows(profiles, now)
    api_keys = api_key_rows(profiles, now)
    rows = secrets + api_keys
    rows.sort(key=lambda row: (STATUS_ORDER.index(row.status), row.username, row.name, row.kind))
    counts: dict[str, int] = dict.fromkeys(STATUS_ORDER, 0)
    for row in rows:
        counts[row.status] += 1
    totals = CredentialTotals(secrets=len(secrets), api_keys=len(api_keys), **counts)
    retval = CredentialsReport(
        scope=scope,
        expiring_within_days=EXPIRING_WITHIN_DAYS,
        idle_after_days=IDLE_AFTER_DAYS,
        totals=totals,
        credentials=rows,
    )
    return retval


__all__ = [
    "STATUS_ORDER",
    "api_key_rows",
    "build_credentials_report",
    "credential_status",
    "secret_rows",
    "secret_uses",
]
