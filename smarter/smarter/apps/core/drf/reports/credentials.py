"""
The credentials report: which passwords exist on the platform, and which of them need attention.

Credentials accumulate. Someone tries out an integration and forgets its API key, a colleague leaves, a provider's key
expires on a Sunday. A credential that nobody uses is a risk without a benefit, and one that is about to expire will
break whatever uses it. The report lists both kinds of credential that Smarter keeps,
:class:`~smarter.apps.core.secret.models.Secret` and :class:`~smarter.apps.core.drf.models.SmarterAuthToken`, with those
that need attention first.

**What it provides**

- :func:`build_credentials_report` builds the report. ``GET /api/web/account/reports/credentials/`` returns it, and the
  web console displays it.
- :func:`credential_status` decides the status of one credential, such as ``expiring`` or ``idle``.
- :func:`secret_rows`, :func:`api_key_rows` and :func:`secret_uses` collect the rows.

**How it works**

For example, the administrator of an account opens the report:

1. :func:`~smarter.apps.core.account.reports.scope.usage_scope` determines whose credentials the administrator may see,
   which are those of the account's users. A superuser sees everyone's, and any other user only their own.
2. :func:`secret_rows` and :func:`api_key_rows` read those credentials, each with its owner, its last use and its
   expiry.
3. :func:`credential_status` compares the dates with the current time. A key that was last used 200 days ago is
   ``idle``, and one that expires next week is ``expiring``.
4. The rows are sorted by status, in the order of :data:`STATUS_ORDER`, so the expired credentials come first.

**Rules**

- The report never contains a credential. It reads neither the encrypted value of a Secret nor the digest or first
  characters of an API key.
- The last use of a Secret isn't always recorded. For example, a Proxy reads its provider's key for every request
  without recording it. A Secret that is attached to a resource is therefore never reported as unused or idle.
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
"""The statuses, in the order in which :func:`credential_status` checks them and the report lists them."""

OWNER_FIELDS = (
    "name",
    "created_at",
    "user_profile_id",
    "user_profile__user__username",
    "user_profile__user__is_active",
    "user_profile__account_id",
    "user_profile__account__company_name",
)
"""The database columns that the rows of both kinds of credential need: the name, the creation date and the owner."""


def credential_status(
    now: datetime,
    expires_at: Optional[datetime],
    last_used_at: Optional[datetime],
    is_active: bool = True,
    used_by: int = 0,
) -> CredentialStatus:
    """
    Return the status of a credential, which is the first of :data:`STATUS_ORDER` that applies.

    :param now: The time of the report.
    :param expires_at: When the credential expires, or None if it never does.
    :param last_used_at: When it was last used, or None if no use was recorded.
    :param is_active: Whether it may be used.
    :param used_by: The number of resources to which it is attached. If it isn't 0, the credential is neither
        ``never_used`` nor ``idle``.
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
    Return the number of resources to which each Secret is attached.

    It makes one query for each model that has a foreign key to a Secret, whatever the number of Secrets.

    :param secret_ids: The ids of the Secrets.
    :returns: The number of resources by the Secret's id. A Secret that is attached to none is omitted.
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
    Return the fields of a report's row that both kinds of credential have.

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
    Return the report's rows for the Secrets of some users.

    :param profiles: The users' profiles.
    :param now: The time of the report.
    :returns: A row for each Secret, without its value.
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
    Return the report's rows for the API keys of some users.

    :param profiles: The users' profiles.
    :param now: The time of the report.
    :returns: A row for each key. Its ``used_by`` is None, because only a Secret's uses are counted.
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
    Build the report on the credentials of the users whom a user may see.

    :param user_profile: The profile of the user who is signed in.
    :param now: The time of the report. Defaults to the current time.
    :returns: The report, whose rows are sorted by status, and then by owner and name.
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
