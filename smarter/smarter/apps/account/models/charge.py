"""
Account Charge Model and Constants
==================================

This module defines the :class:`Charge` model for tracking periodic billing events associated with user profiles.
It also provides constants for charge types and providers, and emits a signal when a new charge is created.

Classes & Constants
-------------------

- :class:`Charge`: Represents a single billing event for a user profile, including provider, charge type, token usage, and references.
- :data:`ChargeTypes`: List of available charge types (completion, plugin, tool, compute).
- :class:`Actuals`, :func:`get_actuals`: what a resource has actually spent in a period of time;
  :func:`get_daily_actuals` and :func:`get_lifetime_actuals`, the same for several resources at once.

Key Features
------------

- Tracks provider, charge type, token usage, and references for each billing event.
- Emits a signal (`new_charge_created`) when a new charge is created for downstream processing.
- Integrates with Smarter logging and signal systems.

Example
-------

.. code-block:: python

    from smarter.apps.account.models import Charge

    charge = Charge.objects.create(
        charge_type="completion",
        prompt_tokens=100,
        completion_tokens=200,
        total_tokens=300,
    )
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional

from django.db import models, transaction
from django.db.models import BigIntegerField, Count, ExpressionWrapper, F, Max, Sum
from django.db.models.functions import (
    ExtractDay,
    ExtractHour,
    ExtractMonth,
    ExtractYear,
)
from django.utils import timezone

from smarter.apps.account.signals import new_charge_created
from smarter.lib import logging
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.enum import SmarterEnumAbstract
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


class ChargeTypes(SmarterEnumAbstract):
    """
    Charge types enumeration.

    This enumeration defines the different types of charges that can be associated with user profiles.
    Each charge type corresponds to a specific billing event, such as prompt completion, plugin usage, or tool usage.

    The charge types are:

    - ``PROMPT_COMPLETION``: a prompt completion charge.
    - ``PLUGIN``: a plugin charge.
    - ``TOOL``: a tool charge.
    - ``COMPUTE``: an hour of infrastructure, e.g. the nodes of an LLMHostCompute. It has no tokens.
    """

    PROMPT_COMPLETION = "completion"
    PLUGIN = "plugin"
    TOOL = "tool"
    COMPUTE = "compute"


CHARGE_TYPES = [
    (ChargeTypes.PROMPT_COMPLETION.value, "Prompt Completion"),
    (ChargeTypes.PLUGIN.value, "Plugin"),
    (ChargeTypes.TOOL.value, "Tool"),
    (ChargeTypes.COMPUTE.value, "Compute"),
]


class Charge(TimestampedModel):
    """
    Charge model for tracking periodic account billing events.

    A signal is emitted when a new charge is created, enabling downstream billing and analytics workflows.

    Represents a single billing event for a resource.

    :param resource_locator: String. The TimestampedModel.resource_locator of the resource that this charge is associated with.
    :param charge_type: String. The type of charge (e.g., completion, plugin, tool).
    :param prompt_tokens: Integer. Number of prompt tokens used.
    :param completion_tokens: Integer. Number of completion tokens used.
    :param total_tokens: Integer. Total tokens used.
    :param total_cost: Decimal. The cost in USD, priced when the charge was made.
    :param model: String. The LLM that was called, or empty.
    :param journal_key: String, optional. The key of the journal entry of the request that made the charge. The
        usage reports of Providers and Proxies join a request's charges, and its journal entry, by it.
    :param aggregated_at: Datetime, optional. When the charge was aggregated, if it is kept after that.

    **Example usage**::

        charge = Charge.objects.create(
            resource_locator=resource_locator,
            charge_type="completion",
            prompt_tokens=100,
            completion_tokens=200,
            total_tokens=300,
        )
    """

    resource_locator = models.CharField(
        max_length=255,
        db_index=True,
        help_text="The TimestampedModel.resource_locator of the resource that this charge is associated with.",
    )
    charge_type = models.CharField(
        max_length=20,
        choices=CHARGE_TYPES,
        default=ChargeTypes.PROMPT_COMPLETION.value,
    )
    prompt_tokens = models.IntegerField()
    completion_tokens = models.IntegerField()
    total_tokens = models.IntegerField()
    total_cost = models.DecimalField(max_digits=18, decimal_places=8, default=Decimal("0"))
    model = models.CharField(
        max_length=255, blank=True, default="", help_text="The LLM that was called, or empty, e.g. for compute."
    )
    journal_key = models.CharField(
        max_length=64,
        null=True,
        blank=True,
        db_index=True,
        help_text=(
            "The key of the SAMJournal entry of the request that made the charge, or null while the journal is off. "
            "A request's charges, one per resource that it is charged to, share it."
        ),
    )
    aggregated_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        help_text=(
            "When the charge was added to AggregatedCharges. A charge with a journal key is kept, for the usage "
            "reports, as long as its journal entry; any other charge is deleted once it is aggregated."
        ),
    )

    def save(self, *args, **kwargs):
        """
        Save the Charge, and send ``new_charge_created`` when it is new.

        :param args: Passed to Django's ``save()``.
        :param kwargs: Passed to Django's ``save()``.
        """
        is_new = self.pk is None

        super().save(*args, **kwargs)
        if is_new:
            new_charge_created.send(sender=self.__class__, charge=self)

    def __str__(self) -> str:
        return f"""{self.resource_locator} - {self.charge_type} - {self.total_tokens} - {self.total_cost}"""


class AggregatedCharges(TimestampedModel):
    """
    AggregatedCharges model for tracking aggregated account billing events.

    Represents aggregated billing data for a specific time period.

    :param year: Integer. The year of the aggregated data.
    :param month: Integer. The month of the aggregated data.
    :param day: Integer. The day of the aggregated data.
    :param hour: Integer. The hour of the aggregated data.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name = "Aggregated Charges"
        verbose_name_plural = "Aggregated Charges"

    year = models.SmallIntegerField()
    month = models.SmallIntegerField()
    day = models.SmallIntegerField()
    hour = models.SmallIntegerField()
    resource_locator = models.CharField(
        max_length=255,
        db_index=True,
        help_text="The TimestampedModel.resource_locator of the resource that this charge is associated with.",
    )
    charge_type = models.CharField(
        max_length=20,
        choices=CHARGE_TYPES,
        default=ChargeTypes.PROMPT_COMPLETION.value,
    )
    records = models.IntegerField()
    prompt_tokens = models.IntegerField()
    completion_tokens = models.IntegerField()
    total_tokens = models.IntegerField()
    total_cost = models.DecimalField(max_digits=18, decimal_places=5, default=Decimal("0"))


@transaction.atomic
def aggregate_charges() -> int:
    """
    Aggregates charges and creates corresponding AggregatedCharges entries.

    Runs hourly from Celery Beat.
    """

    def aggregate_open_charges():
        """Aggregates open charges and creates corresponding AggregatedCharges entries."""
        # only the charges that exist now. Charges that Celery workers create while this runs
        # are aggregated next time, rather than deleted without having been aggregated.
        last_id = Charge.objects.aggregate(last_id=Max("id"))["last_id"]
        if last_id is None:
            return 0
        charges = Charge.objects.filter(id__lte=last_id, aggregated_at__isnull=True)

        aggregates = (
            charges.annotate(
                year=ExtractYear("created_at"),
                month=ExtractMonth("created_at"),
                day=ExtractDay("created_at"),
                hour=ExtractHour("created_at"),
            )
            .values(
                "resource_locator",
                "charge_type",
                "year",
                "month",
                "day",
                "hour",
            )
            .annotate(
                records=Count("id"),
                prompt_tokens=Sum("prompt_tokens"),
                completion_tokens=Sum("completion_tokens"),
                total_tokens=Sum("total_tokens"),
                total_cost=Sum("total_cost"),
            )
        )

        AggregatedCharges.objects.bulk_create(
            [
                AggregatedCharges(
                    resource_locator=row["resource_locator"],
                    charge_type=row["charge_type"],
                    records=row["records"],
                    prompt_tokens=row["prompt_tokens"],
                    completion_tokens=row["completion_tokens"],
                    total_tokens=row["total_tokens"],
                    total_cost=row["total_cost"],
                    year=row["year"],
                    month=row["month"],
                    day=row["day"],
                    hour=row["hour"],
                )
                for row in aggregates
            ]
        )

        retval = charges.count()
        # a charge of a journaled request is kept, as long as its journal entry, for the usage reports: it is
        # marked, so that it is never aggregated, nor counted by get_actuals, twice. Any other charge is deleted.
        journaled = charges.filter(journal_key__isnull=False)
        journaled.update(aggregated_at=timezone.now())
        unjournaled = charges.filter(journal_key__isnull=True)
        unjournaled.delete()
        return retval

    def aggregate_month_end_charges():
        """
        Aggregates charges from the previous month and creates corresponding AggregatedCharges entries.

        Ensures that all charges from the previous month are captured and stored in
        the AggregatedCharges model for reporting and analysis, rolled up to the
        year, month, and last day of the month.
        """
        start_of_this_month = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        end_of_last_month = start_of_this_month - timedelta(microseconds=1)
        start_of_last_month = end_of_last_month.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        aggregated_charges = AggregatedCharges.objects.filter(
            created_at__gte=start_of_last_month, created_at__lt=end_of_last_month
        )

        aggregates = (
            aggregated_charges.annotate(
                created_year=ExtractYear("created_at"),
                created_month=ExtractMonth("created_at"),
                created_day=ExtractDay("created_at"),
            )
            .values("resource_locator", "charge_type", "created_year", "created_month", "created_day")
            .annotate(
                records=Count("id"),
                prompt_tokens=Sum("prompt_tokens"),
                completion_tokens=Sum("completion_tokens"),
                total_tokens=Sum("total_tokens"),
                total_cost=Sum("total_cost"),
            )
        )
        AggregatedCharges.objects.bulk_create(
            [
                AggregatedCharges(
                    resource_locator=row["resource_locator"],
                    charge_type=row["charge_type"],
                    records=row["records"],
                    prompt_tokens=row["prompt_tokens"],
                    completion_tokens=row["completion_tokens"],
                    total_tokens=row["total_tokens"],
                    total_cost=row["total_cost"],
                    year=row["created_year"],
                    month=row["created_month"],
                    day=row["created_day"],
                    hour=0,
                )
                for row in aggregates
            ]
        )
        aggregated_charges.delete()

    retval = aggregate_open_charges()
    aggregate_month_end_charges()
    return retval


def _hour_key(when: datetime) -> int:
    """The year, month, day and hour of a datetime as one sortable integer, e.g. 2026100113."""
    when = timezone.localtime(when)
    return when.year * 1000000 + when.month * 10000 + when.day * 100 + when.hour


@dataclass
class Actuals:
    """What a resource has actually spent in a period of time."""

    records: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    total_cost: Decimal = Decimal("0")

    def add(self, row: SmarterDictType) -> None:
        """Add an aggregate row of Charge or AggregatedCharges sums."""
        self.records += row.get("records") or 0
        self.prompt_tokens += row.get("prompt_tokens") or 0
        self.completion_tokens += row.get("completion_tokens") or 0
        self.total_tokens += row.get("total_tokens") or 0
        self.total_cost += row.get("total_cost") or Decimal("0")


def get_actuals(resource_locator: str, start: Optional[datetime] = None, end: Optional[datetime] = None) -> Actuals:
    """
    What a resource has spent from start up to end, from its charges whether aggregated or not.

    AggregatedCharges have the precision of an hour, so an hour is counted if it begins at or
    after start, and before end. Charges of a previous month are rolled up into days.

    A charge that is kept after it is aggregated (``aggregated_at``) is counted once, in its aggregate.

    :param resource_locator: The TimestampedModel.record_locator of the resource.
    :param start: The beginning of the period. None means the beginning of time.
    :param end: The end of the period, exclusive. None means now.
    """
    end = end or timezone.now()
    retval = Actuals()
    sums = {
        "records": Count("id"),
        "prompt_tokens": Sum("prompt_tokens"),
        "completion_tokens": Sum("completion_tokens"),
        "total_tokens": Sum("total_tokens"),
        "total_cost": Sum("total_cost"),
    }

    charges = Charge.objects.filter(resource_locator=resource_locator, created_at__lt=end, aggregated_at__isnull=True)
    if start:
        charges = charges.filter(created_at__gte=start)
    retval.add(charges.aggregate(**sums))

    aggregated = AggregatedCharges.objects.filter(resource_locator=resource_locator).annotate(
        hour_key=ExpressionWrapper(
            F("year") * 1000000 + F("month") * 10000 + F("day") * 100 + F("hour"), output_field=BigIntegerField()
        )
    )
    aggregated = aggregated.filter(hour_key__lte=_hour_key(end - timedelta(microseconds=1)))
    if start:
        aggregated = aggregated.filter(hour_key__gte=_hour_key(start))
    sums["records"] = Sum("records")
    retval.add(aggregated.aggregate(**sums))
    return retval


def get_daily_actuals(resource_locators: list[str], start: datetime) -> dict[str, dict[date, Actuals]]:
    """
    What each of several resources has spent on each day from start until now, in two queries.

    As :func:`get_actuals`, it counts charges whether they are aggregated or not. Days are the
    local days of ``TIME_ZONE``, as the aggregates' are, and an aggregated hour counts from its
    day on or after start's.

    :param resource_locators: The record locators of the resources, e.g. API keys'.
    :param start: The beginning of the period.
    :returns: Each resource's actuals by day, for the days with charges. A resource without any
        has an empty dict.
    """
    retval: dict[str, dict[date, Actuals]] = {}
    for resource_locator in resource_locators:
        retval[resource_locator] = {}
    if not resource_locators:
        return retval
    sums = {
        "records": Count("id"),
        "prompt_tokens": Sum("prompt_tokens"),
        "completion_tokens": Sum("completion_tokens"),
        "total_tokens": Sum("total_tokens"),
        "total_cost": Sum("total_cost"),
    }
    charges = Charge.objects.filter(
        resource_locator__in=resource_locators, created_at__gte=start, aggregated_at__isnull=True
    )
    charge_rows = (
        charges.annotate(year=ExtractYear("created_at"), month=ExtractMonth("created_at"), day=ExtractDay("created_at"))
        .values("resource_locator", "year", "month", "day")
        .annotate(**sums)
    )
    start_key = _hour_key(start) // 100
    aggregated = AggregatedCharges.objects.filter(resource_locator__in=resource_locators).annotate(
        day_key=ExpressionWrapper(F("year") * 10000 + F("month") * 100 + F("day"), output_field=BigIntegerField())
    )
    aggregated = aggregated.filter(day_key__gte=start_key)
    sums["records"] = Sum("records")
    aggregated_rows = aggregated.values("resource_locator", "year", "month", "day").annotate(**sums)
    for rows in (charge_rows, aggregated_rows):
        for row in rows:
            day = date(row["year"], row["month"], row["day"])
            by_day = retval[row["resource_locator"]]
            if day not in by_day:
                by_day[day] = Actuals()
            by_day[day].add(dict(row))
    return retval


def get_lifetime_actuals(resource_locators: list[str]) -> dict[str, Actuals]:
    """
    What each of several resources has spent since it existed, in two queries.

    As :func:`get_actuals` with no start and no end: a resource's open charges, and every hour of its
    :class:`AggregatedCharges`, which are kept for ever. A charge that is kept after it is aggregated is counted
    once, in its aggregate.

    :param resource_locators: The record locators of the resources, e.g. user profiles'.
    :returns: Each resource's actuals. A resource without any charge has empty actuals.
    """
    retval: dict[str, Actuals] = {}
    for resource_locator in resource_locators:
        retval[resource_locator] = Actuals()
    if not resource_locators:
        return retval
    sums = {
        "records": Count("id"),
        "prompt_tokens": Sum("prompt_tokens"),
        "completion_tokens": Sum("completion_tokens"),
        "total_tokens": Sum("total_tokens"),
        "total_cost": Sum("total_cost"),
    }
    charges = Charge.objects.filter(resource_locator__in=resource_locators, aggregated_at__isnull=True)
    charge_rows = charges.values("resource_locator").annotate(**sums)
    sums["records"] = Sum("records")
    aggregated = AggregatedCharges.objects.filter(resource_locator__in=resource_locators)
    aggregated_rows = aggregated.values("resource_locator").annotate(**sums)
    for rows in (charge_rows, aggregated_rows):
        for row in rows:
            actuals = retval[row["resource_locator"]]
            actuals.add(dict(row))
    return retval


def get_last_charged(resource_locators: list[str]) -> dict[str, datetime]:
    """
    When each of several resources was last charged, in two queries.

    An open charge has its time; an aggregated hour, whose charges may have been deleted, counts as its start, in
    ``TIME_ZONE``, as the aggregates are kept.

    :param resource_locators: The record locators of the resources, e.g. accounts'.
    :returns: Each charged resource's latest charge. A resource that was never charged isn't in it.
    """
    retval: dict[str, datetime] = {}
    if not resource_locators:
        return retval
    charges = Charge.objects.filter(resource_locator__in=resource_locators)
    charge_rows = charges.values("resource_locator").annotate(last=Max("created_at"))
    for row in charge_rows:
        retval[row["resource_locator"]] = row["last"]
    hour_key = ExpressionWrapper(
        F("year") * 1000000 + F("month") * 10000 + F("day") * 100 + F("hour"), output_field=BigIntegerField()
    )
    aggregated = AggregatedCharges.objects.filter(resource_locator__in=resource_locators)
    aggregated_rows = aggregated.values("resource_locator").annotate(last=Max(hour_key))
    for row in aggregated_rows:
        key = row["last"]
        year, rest = divmod(key, 1000000)
        month, rest = divmod(rest, 10000)
        day, hour = divmod(rest, 100)
        naive = datetime(year, month, day, hour)
        hour_start = timezone.make_aware(naive, timezone.get_default_timezone())
        locator = row["resource_locator"]
        if locator not in retval or hour_start > retval[locator]:
            retval[locator] = hour_start
    return retval


__all__ = [
    "Actuals",
    "Charge",
    "AggregatedCharges",
    "ChargeTypes",
    "get_actuals",
    "get_daily_actuals",
    "get_last_charged",
    "get_lifetime_actuals",
]
