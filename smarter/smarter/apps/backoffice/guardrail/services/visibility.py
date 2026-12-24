"""
Who may see, and who may review, a :class:`~smarter.apps.backoffice.guardrail.models.GuardrailEvent`.

An event excerpts the prompt, or the reply, that triggered a guardrail: up to
:data:`~smarter.apps.backoffice.guardrail.services.events.MAX_EXCERPT_LENGTH` characters of it, masked for the ``pii`` and
``secrets`` categories only. So an event belongs to those who manage the LLMClient or Proxy whose prompt it was, never
to the guardrail's owner, whose guardrail other accounts may use.

Reviewing takes more: only an administrator of the account, or a superuser, may mark its events as reviewed, so that
the owner of an LLMClient, e.g. a student, can't dismiss an event of their own prompt.
"""

from typing import Optional, Union

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser
from django.db.models import Q, QuerySet

from smarter.apps.backoffice.guardrail.models import GuardrailEvent
from smarter.apps.core.account.models import User, UserProfile


def administered_account_ids(user: User) -> list[int]:
    """
    The accounts that a user administers, through any of their profiles.

    :param user: The user.
    :returns: The accounts' ids.
    """
    retval: list[int] = []
    for user_profile in UserProfile.objects.filter(user=user).select_related("user", "account"):
        if user_profile.administers_account:
            retval.append(user_profile.account_id)  # type: ignore[attr-defined]
    return retval


def events_of_accounts(account_ids: list[int]) -> Q:
    """
    The events that the administrators of accounts may see and review, whoever owns the LLMClient or Proxy.

    They include those of a private LLMClient or Proxy, which the administrators may not see or manage, so that
    nobody avoids the review of their prompts by keeping their LLMClient private.

    :param account_ids: The accounts' ids.
    :returns: The condition on the events.
    """
    of_the_account = Q(llmclient__user_profile__account__in=account_ids) | Q(
        proxy__user_profile__account__in=account_ids
    )
    sent_by_the_account = Q(proxy__isnull=False, account__in=account_ids)
    retval = of_the_account | sent_by_the_account
    return retval


def visible_events(
    user: Union[AbstractBaseUser, AnonymousUser, None], events: Optional[QuerySet[GuardrailEvent]] = None
) -> QuerySet[GuardrailEvent]:
    """
    The guardrail events that a user may see.

    :param user: The user.
    :param events: The events to choose from. Every event by default.
    :returns: Every event for a superuser. For anyone else, the events of the LLMClients and Proxies that they have
        ownership permission for, and, for an account's administrator, those of every LLMClient and Proxy of the
        account, private ones included, and of the requests that their account sent to any Proxy. An event whose
        LLMClient or Proxy was deleted is a superuser's only. None for an anonymous user.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.proxy.models import Proxy
    from smarter.apps.frontoffice.llmclient.models import LLMClient

    if events is None:
        events = GuardrailEvent.objects.all()
    if not isinstance(user, User):
        return events.none()
    if user.is_superuser:
        return events
    llmclients = LLMClient.objects.with_ownership_permission_for(user=user).values("id")
    proxies = Proxy.objects.with_ownership_permission_for(user=user).values("id")  # type: ignore[attr-defined]
    account_ids = administered_account_ids(user)
    managed = Q(llmclient__in=llmclients) | Q(proxy__in=proxies)
    retval = events.filter(managed | events_of_accounts(account_ids))
    return retval


def reviewable_events(
    user: Union[AbstractBaseUser, AnonymousUser, None], events: Optional[QuerySet[GuardrailEvent]] = None
) -> QuerySet[GuardrailEvent]:
    """
    The guardrail events that a user may mark as reviewed.

    :param user: The user.
    :param events: The events to choose from. Every event by default.
    :returns: Every event for a superuser. For anyone else, the events of the LLMClients and Proxies of the accounts
        that they administer, and of the requests that those accounts sent to any Proxy. So none for a user who
        administers no account, even of an LLMClient that they own.
    """
    if events is None:
        events = GuardrailEvent.objects.all()
    if not isinstance(user, User):
        return events.none()
    if user.is_superuser:
        return events
    account_ids = administered_account_ids(user)
    retval = events.filter(events_of_accounts(account_ids))
    return retval


def may_review(user: Union[AbstractBaseUser, AnonymousUser, None]) -> bool:
    """
    Whether a user may review any account's events: a superuser, or an administrator of an account.

    :param user: The user.
    :returns: True if :func:`reviewable_events` may have events for them.
    """
    if not isinstance(user, User):
        return False
    if user.is_superuser:
        return True
    retval = bool(administered_account_ids(user))
    return retval


__all__ = ["administered_account_ids", "may_review", "reviewable_events", "visible_events"]
