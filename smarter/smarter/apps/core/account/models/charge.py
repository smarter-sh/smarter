"""
Charges: what each use of a resource cost, and the totals that budgets, reports and dashboards read.

LLM providers bill for every token, and an organization has to know who and what spent the money: which student, which
LLMClient, which API key. Smarter therefore writes a charge for each resource that takes part in a call, like the lines
of an itemized bill. Every figure that Smarter reports about spending, and every budget that it enforces, is a sum of
these charges.

**What it provides**

- :class:`Charge`: one use of one resource, with its tokens and its cost in USD. :class:`ChargeTypes` lists what a use
  can be, e.g. a completion or a tool call.
- :class:`AggregatedCharges`: the charges of one resource in one hour, added up. :func:`aggregate_charges` creates them.
- :class:`Actuals`: the total spending of a resource in a period. :func:`get_actuals` returns it for one resource, and
  :func:`get_daily_actuals`, :func:`get_hourly_actuals` and :func:`get_lifetime_actuals` for several at once.
- :func:`get_last_charged`: when each of several resources was last used.

**How it works**

1. A prompt to an LLMClient ends. The harness queues one charge for each resource that took part in it, such as the
   LLMClient, its Provider and the user's UserProfile.
2. The Celery task ``create_charge`` prices the tokens with :class:`~smarter.apps.core.account.models.LLMPrices`, and
   saves the charges. Each save sends ``new_charge_created``, whose receiver evaluates the resource's budgets.
3. Every hour, :func:`aggregate_charges` adds the new charges up into AggregatedCharges.

**Rules**

- Read totals with the ``get_*`` functions, which combine both tables. Adding up the rows of one table gives a wrong
  total: aggregated charges are missing from the first, or the last hour from the second.
- The charges of one request are not added together. Each resource's charge carries the full cost of the request.
- The cost is fixed when the charge is created. A later change of a model's price doesn't alter it.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional

from django.db import models, transaction
from django.db.models import BigIntegerField, Count, ExpressionWrapper, F, Max, Q, Sum
from django.db.models.functions import (
    ExtractDay,
    ExtractHour,
    ExtractMonth,
    ExtractYear,
)
from django.utils import timezone

from smarter.apps.core.account.signals import new_charge_created
from smarter.common.enum import SmarterEnumAbstract
from smarter.lib import logging
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


class ChargeTypes(SmarterEnumAbstract):
    """
    What a charge is for, stored in ``Charge.charge_type``.

    The code that spends chooses the type when it queues the charge. Together with the provider and the model, it finds
    the price in :class:`~smarter.apps.core.account.models.LLMPrices`, and the usage reports select their rows by it.

    - ``PROMPT_COMPLETION``: an LLM's answer to a prompt, whether through an LLMClient or a Proxy.
    - ``PLUGIN``: a call of a plugin by an LLM.
    - ``TOOL``: a call of any other tool, e.g. of an MCPClient or a Vectorstore.
    - ``COMPUTE``: an hour of infrastructure, e.g. the nodes of an LLMHostCompute. It has a cost, but no tokens.
    - ``MEDIA``: an image, a recording or a transcription that a media model made for an LLMClient.
    - ``COMPACTION``: the summary of a long conversation's older turns, which an LLMClient's requests send in their
      place. See :mod:`smarter.apps.backoffice.harness.base.compaction`.
    """

    PROMPT_COMPLETION = "completion"
    PLUGIN = "plugin"
    TOOL = "tool"
    COMPUTE = "compute"
    MEDIA = "media"
    COMPACTION = "compaction"


CHARGE_TYPES = [
    (ChargeTypes.PROMPT_COMPLETION.value, "Prompt Completion"),
    (ChargeTypes.PLUGIN.value, "Plugin"),
    (ChargeTypes.TOOL.value, "Tool"),
    (ChargeTypes.COMPUTE.value, "Compute"),
    (ChargeTypes.MEDIA.value, "Media"),
    (ChargeTypes.COMPACTION.value, "Compaction"),
]


class Charge(TimestampedModel):
    """
    One line of an itemized bill: what a single use of a resource consumed, and what it cost.

    Whenever Smarter spends money on somebody's behalf, it records a charge. A charge might be for:

    - an LLM's answer to a prompt, priced by its tokens;
    - a call of a plugin or of another tool that the LLM decided to use;
    - an image or a recording that a media model produced;
    - an hour of the servers that run a self-hosted LLM, which has a cost but no tokens.

    **One request, several charges**

    The same answer usually concerns several parties, and each of them needs its own bill. For a prompt to an
    LLMClient, Smarter creates one charge for each of these:

    - the LLMClient that answered, and the Provider whose model it called;
    - the person who is billed, and their account. That is the owner of the LLMClient, whoever sent the prompt, except
      in the web console's workbench, where it is the person who is prompting;
    - the Smarter API key that authenticated the request, if there was one.

    Each party can then have its own budget and usage report. It also means that adding up the charges of different
    resources counts the same money more than once: always add up the charges of one resource.

    The Celery task ``create_charge`` creates the charges after a call to an LLM or a tool, and an hourly task creates
    those of an LLMHostCompute.

    Most charges are short-lived. :func:`aggregate_charges` adds them to :class:`AggregatedCharges` every hour, and then
    deletes those without a ``journal_key``.

    **Fields**

    - ``resource_locator``: the record locator of the charged resource, e.g. ``llmclient-rc2x``.
    - ``charge_type``: a value of :class:`ChargeTypes`.
    - ``prompt_tokens``, ``completion_tokens`` and ``total_tokens``: the tokens. They are 0 for compute.
    - ``total_cost``: the cost in USD, priced when the charge was created. It is 0 for a model without a price.
    - ``model``: the LLM that was called, or an empty string, e.g. for compute.
    - ``journal_key``: the key of the request's journal entry, which all of the request's charges share. The usage
      reports of Providers and Proxies join a request's charges and its journal entry by it. It is null while the
      journal is off.
    - ``aggregated_at``: when the charge was added to AggregatedCharges, if it was kept. Leave out the charges that have
      it when you also add up AggregatedCharges, or they are counted twice.

    **Example**::

        Charge.objects.create(
            resource_locator=llmclient.record_locator,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            prompt_tokens=100,
            completion_tokens=200,
            total_tokens=300,
            total_cost=Decimal("0.00013500"),
        )

    Saving a new charge evaluates the budgets of the resource, and can lock it.
    """

    resource_locator = models.CharField(
        max_length=255,
        db_index=True,
        help_text="The TimestampedModel.record_locator of the resource that this charge is associated with.",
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
        """
        Return the charged resource, the type of charge, the number of tokens and the cost.

        :returns: The four values, separated by hyphens.
        """
        return f"""{self.resource_locator} - {self.charge_type} - {self.total_tokens} - {self.total_cost}"""


class AggregatedCharges(TimestampedModel):
    """
    A subtotal of a resource's charges: what it spent on one type of charge in one hour or on one day.

    A busy platform creates a :class:`Charge` for every resource in every request, which is far more detail than
    anybody needs a month later. Once an hour, :func:`aggregate_charges` adds the new charges up into rows of this
    model, as a bookkeeper enters the day's total in a ledger rather than every receipt. For example, a class
    section's 1,200 prompts between 10:00 and 11:00 become one row for its LLMClient, with 1,200 in ``records``, and
    the sums of their tokens and cost.

    The rows are never deleted, so they are the permanent record of what a resource has spent, long after its
    individual charges are gone. Budgets, invoices to a department and the usage charts of the web console all depend
    on them.

    **Fields**

    - ``year``, ``month``, ``day`` and ``hour``: when the charges were made, in the platform's time zone. ``created_at``
      is when they were aggregated, which is later.
    - ``resource_locator`` and ``charge_type``: as in :class:`Charge`.
    - ``records``: how many charges the row adds up.
    - ``prompt_tokens``, ``completion_tokens``, ``total_tokens`` and ``total_cost``: their sums. The cost is in USD.

    The rows of this month have the precision of an hour. Those of earlier months are combined into one row per day,
    whose ``hour`` is 0, so a report of an earlier month can't show hours. An hour of this month can have several rows,
    because the task may run more than once in it.

    Read them with :func:`get_actuals` and the functions like it, which add the charges that aren't aggregated yet.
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
        help_text="The TimestampedModel.record_locator of the resource that this charge is associated with.",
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
    Add the new charges up by the hour, and combine the hours of earlier months into days.

    The Celery Beat task ``aggregate_records`` calls it hourly, and ``manage.py aggregate_charges`` calls it on demand.
    Everything happens in one transaction.

    A charge that has a ``journal_key`` is kept for the usage reports, and marked with ``aggregated_at``. Any other
    charge is deleted once it is aggregated. Charges that are created during the run are left for the next one.

    :returns: The number of charges that were aggregated.
    """

    def aggregate_open_charges():
        """
        Create the hourly AggregatedCharges of the charges that aren't aggregated yet.

        :returns: The number of charges that were aggregated.
        """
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
        Combine the hourly rows of every month before this one into one row per day.

        A row's day is its ``year``, ``month`` and ``day``, when its charges were made. Its ``created_at`` can be in a
        later month, because a day that is combined is itself a new row. A day that already has a single row at hour 0
        is left as it is, so running this again changes nothing.
        """
        today = timezone.localtime(timezone.now())
        before_this_month = Q(year__lt=today.year) | Q(year=today.year, month__lt=today.month)
        past = AggregatedCharges.objects.filter(before_this_month)
        day_fields = ("resource_locator", "charge_type", "year", "month", "day")
        # the days that have an hour after midnight, or more than one row, aren't rolled up yet.
        days = past.values(*day_fields).annotate(rows=Count("id"), last_hour=Max("hour"))
        open_days = days.filter(Q(rows__gt=1) | Q(last_hour__gt=0)).annotate(
            record_sum=Sum("records"),
            prompt_token_sum=Sum("prompt_tokens"),
            completion_token_sum=Sum("completion_tokens"),
            token_sum=Sum("total_tokens"),
            cost_sum=Sum("total_cost"),
        )
        rolled_up: list[AggregatedCharges] = []
        open_keys: set[tuple] = set()
        months: set[tuple[int, int]] = set()
        for row in open_days:
            day = {name: row[name] for name in day_fields}
            open_keys.add(tuple(day.values()))
            months.add((row["year"], row["month"]))
            rolled_up.append(
                AggregatedCharges(
                    **day,
                    hour=0,
                    records=row["record_sum"],
                    prompt_tokens=row["prompt_token_sum"],
                    completion_tokens=row["completion_token_sum"],
                    total_tokens=row["token_sum"],
                    total_cost=row["cost_sum"],
                )
            )
        replaced_ids: list[int] = []
        for year, month in months:
            month_rows = past.filter(year=year, month=month).values_list("id", *day_fields)
            for row_id, *key in month_rows:
                if tuple(key) in open_keys:
                    replaced_ids.append(row_id)
        AggregatedCharges.objects.filter(id__in=replaced_ids).delete()
        AggregatedCharges.objects.bulk_create(rolled_up)

    retval = aggregate_open_charges()
    aggregate_month_end_charges()
    return retval


def _hour_key(when: datetime) -> int:
    """
    Return the local year, month, day and hour of a time as one sortable integer, e.g. ``2026100113``.

    :param when: The time.
    :returns: The integer.
    """
    when = timezone.localtime(when)
    return when.year * 1000000 + when.month * 10000 + when.day * 100 + when.hour


@dataclass
class Actuals:
    """
    What a resource actually spent in a period of time, in tokens and in USD.

    :func:`get_actuals` and the functions like it create one for each resource, or for each resource and period. The
    budgets compare it to their limits, and the API key pages, the reports and the token usage chart display it.

    A new instance is all zeros, which is also the result for a resource that spent nothing. :meth:`add` then adds the
    sums of one query, so that charges and :class:`AggregatedCharges` end up in the same totals.

    **Fields**

    - ``records``: the number of charges, i.e. how often the resource was used.
    - ``prompt_tokens``, ``completion_tokens`` and ``total_tokens``: the tokens.
    - ``total_cost``: the cost in USD. Calls to a model without a price add 0.

    **Example**::

        actuals = get_actuals(llmclient.record_locator, start=timezone.now() - timedelta(days=7))
        actuals.total_cost  # Decimal("4.20")
    """

    records: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    total_cost: Decimal = Decimal("0")

    def add(self, row: SmarterDictType) -> None:
        """
        Add the sums of a query to these totals.

        :param row: The result of a query with the sums of :func:`actuals_sums`. A missing or null sum counts as 0.
        """
        self.records += row.get("records") or 0
        self.prompt_tokens += row.get("prompt_tokens") or 0
        self.completion_tokens += row.get("completion_tokens") or 0
        self.total_tokens += row.get("total_tokens") or 0
        self.total_cost += row.get("total_cost") or Decimal("0")


def actuals_sums() -> SmarterDictType:
    """
    Return the sums that :meth:`Actuals.add` reads, as arguments for ``aggregate()`` or ``annotate()``.

    They fit :class:`Charge`, where each row is one record. A row of :class:`AggregatedCharges` stands for many, so for
    that model the caller replaces ``records`` with ``Sum("records")``.

    :returns: The aggregate expressions by name.
    """
    retval: SmarterDictType = {
        "records": Count("id"),
        "prompt_tokens": Sum("prompt_tokens"),
        "completion_tokens": Sum("completion_tokens"),
        "total_tokens": Sum("total_tokens"),
        "total_cost": Sum("total_cost"),
    }
    return retval


def get_actuals(resource_locator: str, start: Optional[datetime] = None, end: Optional[datetime] = None) -> Actuals:
    """
    Return what a resource spent in a period, from its charges and its aggregated charges.

    An aggregated hour counts if it begins within the period, from the hour of ``start``. Charges of earlier months are
    aggregated by the day, so a period that begins or ends within such a day is only as precise as a day. A charge that
    is kept after it is aggregated counts once.

    :param resource_locator: The record locator of the resource.
    :param start: The beginning of the period. None means from the first charge.
    :param end: The end of the period, exclusive. None means now.
    :returns: The spending. It is all zeros if there are no charges.
    """
    end = end or timezone.now()
    retval = Actuals()
    sums = actuals_sums()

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
    Return what each of several resources spent on each day of a period that ends now, in two queries.

    It counts charges in the same way as :func:`get_actuals`. Days are those of ``TIME_ZONE``. The first day's
    aggregated charges count from its midnight, even if ``start`` is later in the day.

    :param resource_locators: The record locators of the resources, e.g. of API keys.
    :param start: The beginning of the period.
    :returns: For each resource, the spending by day. Days without charges are left out, and a resource without any has
        an empty dict.
    """
    retval: dict[str, dict[date, Actuals]] = {}
    for resource_locator in resource_locators:
        retval[resource_locator] = {}
    if not resource_locators:
        return retval
    sums = actuals_sums()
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


def get_hourly_actuals(resource_locators: list[str], start: datetime) -> dict[str, dict[datetime, Actuals]]:
    """
    Return what each of several resources spent in each hour of a period that ends now, in two queries.

    It counts charges in the same way as :func:`get_actuals`. Hours are those of ``TIME_ZONE``. The charges of earlier
    months are aggregated by the day, and appear in the hour of the day's midnight.

    :param resource_locators: The record locators of the resources.
    :param start: The beginning of the period.
    :returns: For each resource, the spending by the beginning of the hour. Hours without charges are left out, and a
        resource without any has an empty dict.
    """
    retval: dict[str, dict[datetime, Actuals]] = {}
    for resource_locator in resource_locators:
        retval[resource_locator] = {}
    if not resource_locators:
        return retval
    sums = actuals_sums()
    hour_fields = ("resource_locator", "year", "month", "day", "hour")
    charges = Charge.objects.filter(
        resource_locator__in=resource_locators, created_at__gte=start, aggregated_at__isnull=True
    )
    charges = charges.annotate(
        year=ExtractYear("created_at"),
        month=ExtractMonth("created_at"),
        day=ExtractDay("created_at"),
        hour=ExtractHour("created_at"),
    )
    charge_rows = charges.values(*hour_fields).annotate(**sums)
    aggregated = AggregatedCharges.objects.filter(resource_locator__in=resource_locators).annotate(
        hour_key=ExpressionWrapper(
            F("year") * 1000000 + F("month") * 10000 + F("day") * 100 + F("hour"), output_field=BigIntegerField()
        )
    )
    aggregated = aggregated.filter(hour_key__gte=_hour_key(start))
    sums["records"] = Sum("records")
    aggregated_rows = aggregated.values(*hour_fields).annotate(**sums)
    for rows in (charge_rows, aggregated_rows):
        for row in rows:
            naive = datetime(row["year"], row["month"], row["day"], row["hour"])
            hour_start = timezone.make_aware(naive, timezone.get_default_timezone())
            by_hour = retval[row["resource_locator"]]
            if hour_start not in by_hour:
                by_hour[hour_start] = Actuals()
            by_hour[hour_start].add(dict(row))
    return retval


def get_lifetime_actuals(resource_locators: list[str]) -> dict[str, Actuals]:
    """
    Return what each of several resources has spent since it was created, in two queries.

    It gives the same result as :func:`get_actuals` without a start or an end.

    :param resource_locators: The record locators of the resources, e.g. of user profiles.
    :returns: The spending of each resource. It is all zeros for a resource without charges.
    """
    retval: dict[str, Actuals] = {}
    for resource_locator in resource_locators:
        retval[resource_locator] = Actuals()
    if not resource_locators:
        return retval
    sums = actuals_sums()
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
    Return when each of several resources was last charged, in two queries.

    A charge that still exists has an exact time. One that was deleted after it was aggregated has the beginning of its
    hour, or of its day in an earlier month.

    :param resource_locators: The record locators of the resources, e.g. of accounts.
    :returns: The time of each resource's latest charge. A resource that was never charged is left out.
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
    "actuals_sums",
    "get_actuals",
    "get_daily_actuals",
    "get_hourly_actuals",
    "get_last_charged",
    "get_lifetime_actuals",
]
