# pylint: disable=W0613
"""
API view for the Dashboard "Recent Activity" React component.

Returns one page of the journaled activity that the user may see, newest first, from the
:class:`~smarter.lib.journal.models.SAMJournal`: the manifest commands that change something
(``apply``, ``delete``, ``deploy`` and ``undeploy``), and the requests that use an LLM's tokens
(an LLMClient's ``prompt`` and a Proxy's ``passthrough``), with the tokens that each one used.

Who sees what:

- a superuser sees everyone's activity;
- a staff user sees the activity of every user of their account;
- any other user sees their own.

The journal is only written while the ``enable_journal`` waffle switch is active, so the response
says whether it is.
"""

from http import HTTPStatus
from typing import Literal, Optional

from django.core.exceptions import PermissionDenied
from django.db.models import QuerySet
from django.http import HttpRequest, JsonResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from smarter.apps.account.models import User, UserProfile, get_resolved_user
from smarter.apps.prompt.contract.models import PromptChatApiCompletion
from smarter.lib import json
from smarter.lib.django.pagination import ListViewPagination, paginate_queryset
from smarter.lib.django.views import SmarterAuthenticatedWebView
from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active
from smarter.lib.journal.contract.models import SAMJournalApiEntry
from smarter.lib.journal.enum import (
    SmarterJournalApiResponseErrorKeys,
    SmarterJournalApiResponseKeys,
    SmarterJournalCliCommands,
)
from smarter.lib.journal.models import SAMJournal
from smarter.lib.journal.signals import journal_entry_accessed
from smarter.lib.typing import SmarterDictType

PAGE_SIZE = 10
"""The entries of a page of the activity."""

MAX_MESSAGE_LENGTH = 200
"""The longest message of an entry, in characters.

A longer one is truncated.
"""

TOKEN_COMMANDS = (
    SmarterJournalCliCommands.PROMPT.value,
    SmarterJournalCliCommands.PASSTHROUGH.value,
)
"""The journaled commands that send a request to an LLM, and use its tokens."""

ACTIVITY_COMMANDS = (
    SmarterJournalCliCommands.APPLY.value,
    SmarterJournalCliCommands.DELETE.value,
    SmarterJournalCliCommands.DEPLOY.value,
    SmarterJournalCliCommands.UNDEPLOY.value,
    *TOKEN_COMMANDS,
)
"""The journaled commands that the activity lists."""

ActivityScope = Literal["all", "account", "own"]
"""Whose activity the user sees: everyone's, their account's, or their own."""


class ActivityItem(BaseModel):
    """One journaled command of the activity."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(..., description="The journal entry's key, by which its detail is fetched.")
    created_at: Optional[str] = Field(None, description="When the command ran, in ISO 8601.")
    user: Optional[str] = Field(None, description="The username of the user who ran it, or null if anonymous.")
    thing: str = Field(..., description="The kind of resource that it ran on, e.g. Plugin.")
    command: str = Field(..., description="The command, e.g. apply or prompt.")
    status_code: int = Field(..., description="The http status of its response.")
    message: Optional[str] = Field(None, description="The response's message or error, truncated, or null.")
    total_tokens: Optional[int] = Field(
        None, description="The tokens that it used, for a prompt or a passthrough that reported them, or null."
    )


class ActivityPage(BaseModel):
    """One page of the activity that the user may see, and a description of the page."""

    model_config = ConfigDict(extra="forbid")

    journal_enabled: bool = Field(..., description="Whether the journal is being written.")
    scope: ActivityScope = Field(..., description="Whose activity the user sees.")
    items: list[ActivityItem] = Field(..., description="The page's entries, newest first.")
    pagination: ListViewPagination = Field(..., description="The page's number, size, and the count of every page.")


def journal_message(response: object) -> Optional[str]:
    """
    The message of a journaled response, or the description of its error.

    :param response: The journaled response's JSON.
    :returns: The message, truncated to :data:`MAX_MESSAGE_LENGTH`, or None if it has none.
    """
    if not isinstance(response, dict):
        return None
    message = response.get(SmarterJournalApiResponseKeys.MESSAGE)
    error = response.get(SmarterJournalApiResponseKeys.ERROR)
    if not message and isinstance(error, dict):
        message = error.get(SmarterJournalApiResponseErrorKeys.DESCRIPTION)
    if not isinstance(message, str):
        return None
    return message[:MAX_MESSAGE_LENGTH]


def prompt_total_tokens(response: dict) -> Optional[int]:
    """
    The tokens of an LLMClient's journaled prompt: its completion's ``usage.total_tokens``.

    :param response: The journaled response's JSON, whose ``data.completion`` is the chat completion.
    :returns: The total tokens, or None if the response doesn't report them.
    """
    data = response.get(SmarterJournalApiResponseKeys.DATA)
    if not isinstance(data, dict):
        return None
    completion_json = data.get("completion")
    if not isinstance(completion_json, dict):
        return None
    try:
        completion = PromptChatApiCompletion.model_validate(completion_json)
    except ValidationError:
        return None
    if completion.usage is None:
        return None
    return completion.usage.total_tokens


def passthrough_total_tokens(response: dict) -> Optional[int]:
    """
    The tokens of a Proxy's journaled passthrough: its ``usage.totalTokens``.

    :param response: The journaled response's JSON, whose ``usage`` is
        :meth:`smarter.apps.proxy.services.Usage.as_dict`, or null.
    :returns: The total tokens, or None if the provider didn't report them.
    """
    usage = response.get("usage")
    if not isinstance(usage, dict):
        return None
    total_tokens = usage.get("totalTokens")
    if not isinstance(total_tokens, int):
        return None
    return total_tokens


def journal_total_tokens(command: str, response: object) -> Optional[int]:
    """
    The tokens that a journaled command used.

    :param command: The journaled command, e.g. ``prompt``.
    :param response: The journaled response's JSON.
    :returns: The total tokens of a prompt or a passthrough that reported them, otherwise None.
    """
    if not isinstance(response, dict):
        return None
    if command == SmarterJournalCliCommands.PROMPT.value:
        return prompt_total_tokens(response)
    if command == SmarterJournalCliCommands.PASSTHROUGH.value:
        return passthrough_total_tokens(response)
    return None


def activity_scope(user: User) -> ActivityScope:
    """
    Whose activity a user sees.

    :param user: The signed in user.
    :returns: ``all`` for a superuser, ``account`` for a staff user, and ``own`` for anyone else.
    """
    if user.is_superuser:
        return "all"
    if user.is_staff:
        return "account"
    return "own"


def visible_activity(user: User, scope: ActivityScope) -> QuerySet[SAMJournal]:
    """
    The journaled activity that a user may see, newest first.

    :param user: The signed in user.
    :param scope: Whose activity the user sees, from :func:`activity_scope`.
    :returns: The journal entries of :data:`ACTIVITY_COMMANDS` that the user may see, with their users.
    """
    entries = SAMJournal.objects.filter(command__in=ACTIVITY_COMMANDS)
    if scope == "account":
        user_profile = UserProfile.get_cached_object(user=user)
        if user_profile is None:
            # a staff user without an account has no account's activity to see, only their own.
            entries = entries.filter(user=user)
        else:
            account_profiles = UserProfile.objects.filter(account=user_profile.account)
            account_user_ids = account_profiles.values("user_id")
            entries = entries.filter(user_id__in=account_user_ids)
    elif scope == "own":
        entries = entries.filter(user=user)
    entries = entries.select_related("user").order_by("-created_at")
    return entries


def requested_page(request: HttpRequest) -> Optional[str]:
    """
    The page in the request's JSON body, ``{"page": 2}``, or None for the first.

    :param request: The request.
    :returns: The page's number, as the string that :func:`paginate_queryset` reads, or None.
    """
    try:
        body = json.loads(request.body or b"{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(body, dict):
        return None
    page = body.get("page")
    if page is None:
        return None
    return str(page)


def activity_item(entry: SAMJournal) -> ActivityItem:
    """
    One journal entry, as the activity lists it.

    :param entry: The journal entry, whose ``user`` was fetched with it.
    :returns: Its item.
    """
    response = entry.response
    username = None
    if entry.user is not None:
        username = entry.user.username
    created_at = None
    if entry.created_at is not None:
        created_at = entry.created_at.isoformat()
    item = ActivityItem(
        key=entry.key,
        created_at=created_at,
        user=username,
        thing=entry.thing,
        command=entry.command,
        status_code=entry.status_code,
        message=journal_message(response),
        total_tokens=journal_total_tokens(entry.command, response),
    )
    return item


def signed_in_user(request: HttpRequest) -> User:
    """
    The request's signed in user.

    :param request: The request, which SmarterAuthenticatedWebView only lets through when a user is signed in.
    :returns: The user.
    :raises PermissionDenied: For an anonymous request, which can't happen.
    """
    user = get_resolved_user(request.user)
    if not isinstance(user, User):
        # unreachable: SmarterAuthenticatedWebView only lets a signed in user through.
        raise PermissionDenied("The activity of an anonymous user is not available.")
    return user


class ActivityView(SmarterAuthenticatedWebView):
    """
    One page of the journaled activity that the user may see.

    A ``POST`` with ``{"page": 2}`` returns that page; without one, the first. The response is an
    :class:`ActivityPage`:

    .. code-block:: json

        {
            "journal_enabled": true,
            "scope": "own",
            "items": [
                {
                    "key": "3f5a0c9e...",
                    "created_at": "2026-10-04T17:20:16+00:00",
                    "user": "admin",
                    "thing": "LLMClient",
                    "command": "prompt",
                    "status_code": 200,
                    "message": null,
                    "total_tokens": 1053
                }
            ],
            "pagination": {"page": 1, "pageSize": 10, "numPages": 3, "count": 27, "...": "..."}
        }
    """

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return one page of the activity that the user may see, and whether the journal is enabled.

        :param request: The request, whose JSON body may name a page.
        :returns: An :class:`ActivityPage`, as JSON.
        """
        user = signed_in_user(request)
        scope = activity_scope(user)
        entries = visible_activity(user, scope)
        page, pagination = paginate_queryset(
            entries,
            page=requested_page(request),
            page_size=str(PAGE_SIZE),
            search_fields=(),
            sort_fields={},
        )
        items = [activity_item(entry) for entry in page]
        activity = ActivityPage(
            journal_enabled=switch_is_active(SmarterWaffleSwitches.ENABLE_JOURNAL),
            scope=scope,
            items=items,
            pagination=ListViewPagination.model_validate(pagination),
        )
        retval: SmarterDictType = activity.model_dump(mode="json", by_alias=True)
        return JsonResponse(retval, status=HTTPStatus.OK)


class ActivityDetailView(SmarterAuthenticatedWebView):
    """
    One journal entry of the activity, by its key, with its request and response documents.

    The user may open only an entry of the activity that they may see (see :func:`visible_activity`). The
    documents are the journal's, whose credentials and Secret values were redacted when they were written.
    Each read sends the ``journal_entry_accessed`` signal, as the journal's REST api does.
    """

    def post(self, request: HttpRequest, key: str, *args, **kwargs) -> JsonResponse:
        """
        Return the journal entry, if the user may see it.

        :param request: The request.
        :param key: The journal entry's key, from the url.
        :returns: A :class:`~smarter.lib.journal.contract.models.SAMJournalApiEntry`, as JSON, or a 404 if
            there is no such entry in the activity that the user may see.
        """
        user = signed_in_user(request)
        scope = activity_scope(user)
        entries = visible_activity(user, scope)
        entry = entries.filter(key=key).first()
        if entry is None:
            return JsonResponse({"error": "Not found."}, status=HTTPStatus.NOT_FOUND)
        journal_entry_accessed.send(sender=self.__class__, journal=entry, user=user)
        detail = SAMJournalApiEntry.from_model(entry)
        retval: SmarterDictType = detail.model_dump(mode="json")
        return JsonResponse(retval, status=HTTPStatus.OK)
