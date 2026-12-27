"""
The Django admin pages of the Smarter Journal, on which staff read who asked the platform to do what.

Support often begins with a question about the past. Why did yesterday's ``smarter apply`` fail? What did the help
desk's LLMClient answer to this customer? Each request to the Smarter API is recorded as a
:class:`~smarter.apps.core.journal.models.SAMJournal` entry, and these pages are where a person finds the entry and
reads it.

**What it provides**

- :class:`SAMJournalAdmin` is the list of entries, and the page of one entry.
- :func:`prompt_text` and :func:`response_text` find the question and the answer in an entry of a chat completion, so
  that a reader doesn't have to look for them in the JSON. The Pydantic models :class:`ChatCompletionRequestDocument`
  and :class:`ChatCompletionRequestBody` validate the request, and the OpenAI SDK's
  :class:`~openai.types.chat.ChatCompletion` the response.
- :func:`completion_document` finds the completion in each of the formats in which Smarter has journaled one.

**How it works**

For example, a student writes "What's the weather in San Francisco?" to an LLMClient, and later asks for help with the
answer:

1. A member of staff opens the list, which has the newest entries first, and searches for the student's username.
2. The list shows when each request was made, by whom, its thing and command (here ``LLMClient`` and ``prompt``), its
   HTTP status and its duration. It doesn't load the two documents, which can be large.
3. The entry's page loads them. **Prompt** shows the student's last message, and **Response text** what the LLM replied.
   The complete request and response are below, as JSON.

**Rules**

- A staff user sees the entries of the users of the accounts that they administer, and can only read them. A superuser
  sees every entry.
- The request's credentials are redacted before an entry is saved, by
  :class:`~smarter.lib.django.http.serializers.HttpAnonymousRequestSerializer`. What people wrote is not, so treat the
  pages as private.
- **Prompt** and **Response text** are empty for an entry that isn't a chat completion, such as that of an ``apply``.
"""

from collections.abc import Iterable
from typing import Union, cast

from django.apps import apps
from django.contrib import admin
from openai.types.chat import (
    ChatCompletion,
    ChatCompletionContentPartParam,
    ChatCompletionMessageParam,
    ChatCompletionUserMessageParam,
)
from pydantic import BaseModel, ConfigDict, JsonValue, ValidationError

from smarter.apps.core.account.admin.site import (
    SmarterStaffOnlyModelAdmin,
    smarter_admin_account_ids,
    smarter_admin_user,
    smarter_restricted_admin_site,
)
from smarter.lib import json
from smarter.lib.openai.enum import OpenAIMessageKeys

from .enum import SmarterJournalApiResponseKeys
from .models import DOCUMENT_FIELDS, SAMJournal


class ChatCompletionRequestBody(BaseModel):
    """
    The body of a request for a chat completion: the conversation that a client sent to an LLM.

    A client sends the whole conversation with each prompt, as a list of messages: the system prompt, what the user
    wrote, and what the LLM answered before. The admin page of a journal entry needs this list to show what the user
    asked. :func:`prompt_text` validates the entry's request with this model, inside a
    :class:`ChatCompletionRequestDocument`. A body without a valid list of messages, e.g. a manifest, fails the
    validation, and the page then shows no prompt.

    **Fields**

    - ``messages``: the conversation, the oldest message first. Each message is one of the OpenAI SDK's
      :class:`~openai.types.chat.ChatCompletionMessageParam` types.

    The body's other fields, e.g. ``model``, are accepted and not used. If a message's ``content`` is a list of parts,
    Pydantic validates each part only when :func:`user_message_text` reads it.
    """

    model_config = ConfigDict(extra="allow")

    messages: list[ChatCompletionMessageParam]


class ChatCompletionRequestDocument(BaseModel):
    """
    A journal entry's request document, when the request was a prompt.

    The journal keeps an HTTP request as one JSON document: its URL, its method, some of its headers, and its body. This
    model selects the body, and requires that it is a chat completion request. :func:`prompt_text` uses it to
    distinguish the entries that have a prompt from all others.

    **Fields**

    - ``body``: the request's body, as the client sent it, with its credentials redacted.

    The document's other fields are accepted and not used.
    """

    model_config = ConfigDict(extra="allow")

    body: ChatCompletionRequestBody


def user_message_text(content: Union[str, Iterable[ChatCompletionContentPartParam]]) -> str:
    """
    Return the text of a ``user`` message's ``content``.

    :param content: A string, or the message's content parts, of which only ``text`` parts have text.
    :returns: The text, with the text parts joined by newlines.
    :raises ValidationError: If a content part isn't one of the SDK's.
    """
    if isinstance(content, str):
        return content
    texts = []
    for part in content:
        if part["type"] == "text":
            texts.append(part["text"])
    text = "\n".join(texts)
    return text


def prompt_text(request: JsonValue) -> str:
    """
    Return the prompt of a journaled chat completion request: the last ``user`` message in its body.

    :param request: The entry's request document, whose ``body`` is the OpenAI chat completion request.
    :returns: The prompt, or an empty string if the body holds no valid chat messages, or no ``user``
        message.
    """
    try:
        document = ChatCompletionRequestDocument.model_validate(request)
        messages = document.body.messages
        for message in reversed(messages):
            if message[OpenAIMessageKeys.MESSAGE_ROLE_KEY] == OpenAIMessageKeys.USER_MESSAGE_KEY:
                # type checkers narrow a message by its role only when the role is a literal string.
                user = cast(ChatCompletionUserMessageParam, message)
                text = user_message_text(user[OpenAIMessageKeys.MESSAGE_CONTENT_KEY])
                return text
    except ValidationError:
        return ""
    return ""


def completion_document(response: JsonValue) -> JsonValue:
    """
    Return the chat completion in a journaled response document.

    Smarter journals a chat completion in one of three envelopes:

    - the completion itself, possibly with Smarter's ``api`` and ``metadata`` beside its fields.
    - a prompt to an LLMClient, chat contract version 2: ``{"data": {"completion": {...}, ...}}``.
    - a prompt to an LLMClient, chat contract version 1: ``{"data": {"statusCode": ..., "body": ...}}``,
      whose body is the completion, as a dict or a JSON string, or, if the LLM provider failed,
      ``{"error": ..., "response": <the completion>}``.

    :param response: The entry's response document.
    :returns: The completion, or the response itself if it is in none of the LLMClient envelopes.
    """
    if not isinstance(response, dict):
        return response
    data = response.get(SmarterJournalApiResponseKeys.DATA)
    if not isinstance(data, dict):
        return response
    if "completion" in data:
        return data["completion"]
    body = data.get("body")
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except ValueError:
            return None
    if isinstance(body, dict) and "error" in body:
        return body.get("response")
    return body


def response_text(response: JsonValue) -> str:
    """
    Return the reply of a journaled chat completion: its first choice's message.

    :param response: The entry's response document, in any of the envelopes that
        :func:`completion_document` reads.
    :returns: The reply, or an empty string if the response is not a chat completion, or its message
        has no content, e.g. only tool calls.
    """
    try:
        completion = ChatCompletion.model_validate(completion_document(response))
    except ValidationError:
        return ""
    if not completion.choices:
        return ""
    content = completion.choices[0].message.content
    if content is None:
        return ""
    return content


class SAMJournalAdmin(SmarterStaffOnlyModelAdmin):
    """
    The pages on which staff look up journal entries, to find out what a user asked and what the platform answered.

    The list has one row for each request: when it was made, by whom, what it was, how it ended, and how long it took in
    milliseconds. A search matches the entry's key, its thing and command, and the user's username and email address, so
    the key that a client received in a response leads to its entry.

    The page of an entry adds **Prompt** and **Response text**, from :meth:`prompt` and :meth:`reply`, and the two
    documents.

    Staff see the entries of the users of the accounts that they administer (:meth:`get_queryset`), and can't change or
    delete them. A superuser sees all entries, and can delete them. Even a superuser can't change an entry's documents,
    its time or its duration here.
    """

    readonly_fields = ("created_at", "duration_ms", "prompt", "reply", "request", "response")
    list_display = ("created_at", "user", "thing", "command", "status_code", "duration_ms")
    raw_id_fields = ("user",)
    search_fields = ("key", "user__username", "user__email", "thing", "command")
    ordering = ("-created_at",)
    date_hierarchy = "created_at"

    def get_queryset(self, request):
        """
        Return the entries that the user may see, without loading their documents.

        A superuser sees every entry. A staff user sees those of the users of the accounts that they administer. The two
        documents are deferred, so Django loads them only for the entry whose page is opened.

        :param request: The admin's request.
        :returns: The entries. The queryset is empty if the request has no signed-in user.
        """
        queryset = super().get_queryset(request)
        queryset = queryset.defer(*DOCUMENT_FIELDS)
        user = smarter_admin_user(request)
        if user is None:
            return queryset.none()
        if user.is_superuser:
            return queryset
        # the account app imports the journal, so its UserProfile model is looked up by name.
        user_profile_model = apps.get_model("account", "UserProfile")
        account_users = user_profile_model.objects.filter(account_id__in=smarter_admin_account_ids(user)).values(
            "user_id"
        )
        return queryset.filter(user_id__in=account_users)

    @admin.display(description="Prompt")
    def prompt(self, obj: SAMJournal) -> str:
        """
        Return the entry's prompt, e.g. ``What's the weather in San Francisco?``.

        :param obj: The journal entry.
        :returns: The prompt, or an empty string if the entry is not a prompt.
        """
        return prompt_text(obj.request)

    @admin.display(description="Response text")
    def reply(self, obj: SAMJournal) -> str:
        """
        Return the LLM's reply to the entry's prompt, e.g. ``It's 63F right now``.

        :param obj: The journal entry.
        :returns: The reply, or an empty string if the response is not a chat completion.
        """
        return response_text(obj.response)


smarter_restricted_admin_site.register(SAMJournal, SAMJournalAdmin)
