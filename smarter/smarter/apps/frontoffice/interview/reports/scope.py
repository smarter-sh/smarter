"""
Which of an Interview's runs a user may see in its reports, and how a run's record is read.

A run belongs to the chat session of an LLMClient, and its answers belong to the person who gave them, so the reports
show each user only the runs that they have a right to. :func:`report_scope` decides it: a superuser sees every run,
the Interview's owner sees the runs of every LLMClient that uses it, and anyone else who may read the Interview sees
the runs of the LLMClients that they own. :func:`report_interview` finds the Interview only if the user may read it,
so the api answers 404 for one they may not.

:func:`visible_runs` and :func:`in_range` narrow the runs to the scope and the days that the report asks for, and
:func:`record_of` reads a finished run's record. A record that can't be read is skipped with a warning that names only
the run's id: its answers can hold personal data, which is never logged.
"""

from datetime import datetime, time, timedelta
from typing import Optional

from django.db.models import QuerySet
from django.utils import timezone

from smarter.apps.core.account.models import UserProfile
from smarter.apps.frontoffice.interview.api.web.reports.contract import (
    InterviewReportQuery,
    InterviewReportScope,
)
from smarter.apps.frontoffice.interview.models import Interview, InterviewSession
from smarter.apps.frontoffice.interview.modes import InterviewRecord
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


###############################################################################
# Who sees which runs
###############################################################################
def report_interview(user_profile: UserProfile, interview_id: int) -> Optional[Interview]:
    """
    Return an Interview that a user may report on.

    :param user_profile: The user's profile.
    :param interview_id: The Interview's id.
    :returns: The Interview, or None if there is none, or the user may not read it.
    """
    user = user_profile.user
    readable = Interview.objects.with_read_permission_for(user)  # type: ignore[attr-defined]
    interview = readable.filter(pk=interview_id).first()
    return interview


def report_scope(user_profile: UserProfile, interview: Interview) -> InterviewReportScope:
    """
    Return whose runs of an Interview a user sees.

    See the module's docstring.

    :param user_profile: The user's profile. They may read the Interview.
    :param interview: The Interview.
    :returns: ``all`` for a superuser, ``interview`` for its owner, ``llmclients`` for anyone else.
    """
    if user_profile.user.is_superuser:
        return "all"
    if interview.user_profile_id == user_profile.pk:  # type: ignore[attr-defined]
        return "interview"
    return "llmclients"


def visible_runs(user_profile: UserProfile, interview: Interview, scope: InterviewReportScope) -> QuerySet:
    """
    Return the runs of an Interview that a user sees.

    :param user_profile: The user's profile.
    :param interview: The Interview.
    :param scope: Whose runs they see, from :func:`report_scope`.
    :returns: The runs, with their LLMClients.
    """
    runs = InterviewSession.objects.filter(interview=interview).select_related("prompt__llmclient")
    if scope == "llmclients":
        runs = runs.filter(prompt__llmclient__user_profile=user_profile)
    return runs


def in_range(runs: QuerySet, query: InterviewReportQuery) -> QuerySet:
    """
    Return the runs that started in a query's range of days.

    :param runs: The runs.
    :param query: The query, whose ``start`` and ``end`` are each optional.
    :returns: The runs that started on or after the first day, and before the end of the last.
    """
    current_timezone = timezone.get_current_timezone()
    if query.start is not None:
        first_moment = datetime.combine(query.start, time.min, tzinfo=current_timezone)
        runs = runs.filter(created_at__gte=first_moment)
    if query.end is not None:
        next_day = query.end + timedelta(days=1)
        end_moment = datetime.combine(next_day, time.min, tzinfo=current_timezone)
        runs = runs.filter(created_at__lt=end_moment)
    return runs


def record_of(run: InterviewSession) -> Optional[InterviewRecord]:
    """
    Return a run's record.

    :param run: The run.
    :returns: Its record, or None if it hasn't ended, or its record can't be read.
    """
    if not run.result:
        return None
    try:
        record = InterviewRecord.model_validate(run.result)
    except ValueError:
        logger.warning("run %s has a record that can't be read.", run.pk)
        return None
    return record


__all__ = ["report_interview", "report_scope", "visible_runs", "in_range", "record_of"]
