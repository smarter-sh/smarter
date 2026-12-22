"""
Test the feedback api: a person's like or dislike of one of the LLM's messages, or their pick of a side-by-side pair.

See :mod:`smarter.apps.backoffice.prompt.views.detailviews.prompt_feedback_view`.
"""

import secrets
from http import HTTPStatus
from typing import Optional
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse
from django.test import Client, RequestFactory, override_settings

from smarter.apps.backoffice.prompt.content_choices import VARIANT_KEY
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiErrorResponse,
    PromptChatApiFeedbackResponse,
    PromptChatApiSmarterContentChoice,
)
from smarter.apps.backoffice.prompt.experiments import SIDE_BY_SIDE_QUESTION
from smarter.apps.backoffice.prompt.models import (
    ContentChoice,
    ContentChoiceAnswer,
    Feedback,
    Prompt,
)
from smarter.apps.backoffice.prompt.views.detailviews import (
    PromptConfigView,
    PromptFeedbackView,
)
from smarter.apps.backoffice.prompt.views.detailviews.prompt_feedback_view import (
    has_message,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    identified,
    marked,
    message_id_of,
)
from smarter.apps.backoffice.visitor.models import Visitor, VisitorPreference
from smarter.apps.backoffice.visitor.tests.base_classes import (
    TestVisitorQueuedTasksMixin,
)
from smarter.apps.backoffice.visitor.visitors import VISITOR_HEADER
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.frontoffice.llmclient.api.v1.urls import LLMClientApiV1ReverseViews
from smarter.apps.frontoffice.llmclient.end_users import EndUser
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings
from smarter.lib import json
from smarter.lib.django.shortcuts import reverse
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import assistant_message, user_message
from smarter.lib.typing import SmarterDictType, required

from .base_classes import TestPromptQueuedTasksMixin
from .thread_rows import store_thread

CONFIG_VIEW = "smarter.apps.backoffice.prompt.views.detailviews.prompt_config_view"
LIKE = Feedback.Votes.LIKE.value
DISLIKE = Feedback.Votes.DISLIKE.value
NEUTRAL = Feedback.Votes.NEUTRAL.value


class FeedbackViewTestBase(TestAccountMixin):
    """A deployed LLMClient that takes feedback, with a chat session, and the helpers that call its feedback api."""

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_feedback_view_{self.hash_suffix}", user_profile=self.user_profile, deployed=True
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)
        self.addCleanup(Prompt.objects.filter(llmclient=self.llmclient).delete)
        self.take_feedback(buttons=True)
        answer = identified(assistant_message("hi"))
        self.message_id = message_id_of(answer)
        self.thread = [marked(user_message("hello"), False), marked(answer, True)]
        self.prompt = self.create_prompt()

    def take_feedback(self, buttons: bool = False, swipe: bool = False) -> None:
        """Set the LLMClient's spec.config.feedback."""
        LLMClient.objects.filter(pk=self.llmclient.pk).update(feedback_buttons=buttons, feedback_swipe=swipe)
        self.llmclient.refresh_from_db()

    def create_prompt(self, end_user: str = "") -> Prompt:
        """A chat session with one answer."""
        prompt = Prompt.objects.create(
            session_key=secrets.token_hex(32),
            user_profile=self.user_profile,
            llmclient=self.llmclient,
            end_user=end_user,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.example.com",
        )
        store_thread(prompt, self.thread)
        return prompt

    def post(
        self,
        data: SmarterDictType,
        path: str = "/feedback/",
        view: type[PromptConfigView] = PromptFeedbackView,
        headers: Optional[dict[str, str]] = None,
    ) -> HttpResponse:
        """POST to a deployed LLMClient's own host, as an anonymous visitor."""
        host = f"test.{self.account.account_number}.{smarter_settings.environment_api_domain}"
        request = RequestFactory().post(
            path, data=data, content_type="application/json", HTTP_HOST=host, headers=headers or {}
        )
        request.user = AnonymousUser()
        with (
            override_settings(ALLOWED_HOSTS=["*"]),
            patch(f"{CONFIG_VIEW}.get_cached_llmclient_by_request", return_value=self.llmclient),
        ):
            response = view.as_view()(request)
        assert isinstance(response, HttpResponse)
        return response

    def feedback(self, vote: Optional[str], message_id: Optional[str] = None) -> SmarterDictType:
        """The api's smarter_feedback object, for the session's answer by default."""
        if message_id is None:
            message_id = self.message_id
        return {
            _InternalKeys.SMARTER_FEEDBACK_KEY: {
                OpenAIMessageKeys.SMARTER_MESSAGE_ID_KEY: message_id,
                "vote": vote,
            }
        }

    def vote(
        self, vote: Optional[str], session_key: Optional[str] = None, message_id: Optional[str] = None
    ) -> HttpResponse:
        """Vote in the session, or in another one."""
        data = {"session_key": session_key or self.prompt.session_key, **self.feedback(vote, message_id)}
        return self.post(data)

    def votes(self) -> list[tuple[str, str]]:
        """The saved votes of the session."""
        return list(Feedback.objects.filter(prompt=self.prompt).values_list("message_id", "vote"))

    def assertError(self, response: HttpResponse, status: HTTPStatus, text: str) -> None:
        """The response is the chat contract's error, with this status and text, and nothing was saved."""
        self.assertEqual(response.status_code, status, response.content[:500])
        error = PromptChatApiErrorResponse.model_validate(json.loads(response.content)).error
        self.assertIn(text, error.description)
        self.assertFalse(Feedback.objects.filter(prompt__llmclient=self.llmclient).exists())


class TestPromptFeedbackView(FeedbackViewTestBase):
    """Test the feedback api, as the deployed chat and the workbench call it."""

    def test_like_dislike_and_withdraw(self):
        """A message has one vote, which the person can change, and withdraw."""
        for vote, saved in (
            (LIKE, [(self.message_id, LIKE)]),
            (LIKE, [(self.message_id, LIKE)]),
            (DISLIKE, [(self.message_id, DISLIKE)]),
            (NEUTRAL, [(self.message_id, NEUTRAL)]),
            (None, []),
            (None, []),
        ):
            with self.subTest(vote=vote):
                response = self.vote(vote)
                self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
                payload = json.loads(response.content)
                PromptChatApiFeedbackResponse.model_validate(payload)
                self.assertEqual(payload["data"], self.feedback(vote))
                self.assertEqual(self.votes(), saved)

    def test_swipe_alone_takes_feedback(self):
        self.take_feedback(swipe=True)
        self.assertEqual(self.vote(LIKE).status_code, HTTPStatus.OK)

    def test_an_llmclient_that_takes_no_feedback(self):
        self.take_feedback()
        self.assertError(self.vote(LIKE), HTTPStatus.FORBIDDEN, "takes no feedback")

    def test_invalid_requests(self):
        """The error names the field, and never repeats its value."""
        response = self.vote("adore")
        self.assertError(response, HTTPStatus.BAD_REQUEST, "Check: smarter_feedback.vote")
        self.assertNotIn(b"adore", response.content)
        self.assertError(self.vote(LIKE, message_id=""), HTTPStatus.BAD_REQUEST, "smarter_feedback.smarter_message_id")
        without_the_key = self.post({"session_key": self.prompt.session_key, "vote": LIKE})
        self.assertError(without_the_key, HTTPStatus.BAD_REQUEST, "Check: smarter_feedback.")

    def test_an_unknown_message(self):
        self.assertError(self.vote(LIKE, message_id="nothing"), HTTPStatus.NOT_FOUND, "Message not found")

    def test_an_unknown_session_is_not_started(self):
        before = Prompt.objects.filter(llmclient=self.llmclient).count()
        response = self.vote(LIKE, session_key=secrets.token_hex(32))
        self.assertError(response, HTTPStatus.NOT_FOUND, "Chat session not found")
        response = self.post(self.feedback(LIKE))
        self.assertError(response, HTTPStatus.NOT_FOUND, "Chat session not found")
        self.assertEqual(Prompt.objects.filter(llmclient=self.llmclient).count(), before)

    def test_another_llmclients_session(self):
        other = LLMClient.objects.create(
            name=f"test_other_feedback_{self.hash_suffix}", user_profile=self.user_profile, feedback_buttons=True
        )
        self.addCleanup(LLMClient.objects.filter(pk=other.pk).delete)
        Prompt.objects.filter(pk=self.prompt.pk).update(llmclient=other)
        self.addCleanup(Prompt.objects.filter(pk=self.prompt.pk).delete)
        self.assertError(self.vote(LIKE), HTTPStatus.NOT_FOUND, "Chat session not found")

    def test_a_signed_in_users_session(self):
        """Only the user who started a session may vote in it."""
        key = secrets.token_hex(32)
        session = self.create_prompt(end_user=key)
        self.assertError(
            self.vote(LIKE, session_key=session.session_key), HTTPStatus.NOT_FOUND, "Chat session not found"
        )
        with patch(f"{CONFIG_VIEW}.authenticate_end_user", return_value=EndUser(user_id="ada", key=key)):
            self.assertEqual(self.vote(LIKE, session_key=session.session_key).status_code, HTTPStatus.OK)
            self.assertFalse(Feedback.objects.filter(prompt=self.prompt).exists())
            self.assertTrue(Feedback.objects.filter(prompt=session).exists())
            # nor may they vote in an anonymous one.
            self.assertEqual(self.vote(LIKE).status_code, HTTPStatus.NOT_FOUND)

    def test_get_is_not_allowed(self):
        client = Client()
        client.force_login(self.admin_user)
        url = f"{self.api_url(by_id=False)}?session_key={self.prompt.session_key}"
        self.assertEqual(client.get(url).status_code, HTTPStatus.METHOD_NOT_ALLOWED)

    def api_url(self, by_id: bool) -> str:
        """The platform api's url."""
        name = LLMClientApiV1ReverseViews.feedback_view_by_hashed_id
        kwargs: SmarterDictType = {"hashed_id": self.llmclient.hashed_id}
        if by_id:
            name = LLMClientApiV1ReverseViews.feedback_view_by_id
            kwargs = {"llmclient_id": self.llmclient.pk}
        return reverse(f"{LLMClientApiV1ReverseViews.namespace}:{name}", kwargs=kwargs)

    def test_the_platform_api(self):
        """The workbench votes by the LLMClient's id, with the session key in the url, as its other requests have it."""
        client = Client()
        client.force_login(self.admin_user)
        data = json.dumps(self.feedback(LIKE))
        for by_id in (False, True):
            with self.subTest(by_id=by_id):
                Feedback.objects.filter(prompt=self.prompt).delete()
                url = f"{self.api_url(by_id)}?session_key={self.prompt.session_key}"
                response = client.post(url, data=data, content_type="application/json")
                self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
                self.assertEqual(self.votes(), [(self.message_id, LIKE)])

    def test_the_configuration_returns_the_votes(self):
        """A page that is reloaded shows the buttons that the person pressed."""
        self.vote(DISLIKE)
        body = {"session_key": self.prompt.session_key}
        data = json.loads(self.post(body, path="/config/", view=PromptConfigView).content)["data"]
        self.assertEqual(data["llmclient"]["feedback"], {"buttons": True, "swipe": False, "profile": False})
        self.assertEqual(data["history"]["feedback"], [self.feedback(DISLIKE)])
        self.assertEqual(data["history"]["chat_history"][1][OpenAIMessageKeys.SMARTER_MESSAGE_ID_KEY], self.message_id)
        # an LLMClient that stops taking feedback stops returning it.
        self.take_feedback()
        data = json.loads(self.post(body, path="/config/", view=PromptConfigView).content)["data"]
        self.assertEqual(data["llmclient"]["feedback"], {"buttons": False, "swipe": False, "profile": False})
        self.assertEqual(data["history"]["feedback"], [])

    def test_the_journal_never_counts_a_vote_as_a_prompt(self):
        """The usage reports count the journal's prompt commands."""
        module = "smarter.apps.backoffice.prompt.views.detailviews.prompt_feedback_view"
        with patch(f"{module}.SmarterJournaledJsonResponse", wraps=SmarterJournaledJsonResponse) as journaled:
            self.vote(LIKE)
        self.assertEqual(journaled.call_args.kwargs["command"], SmarterJournalCliCommands.PROMPT_CONFIG)

    def test_has_message_in_an_empty_thread(self):
        self.assertFalse(has_message([], self.message_id))

    def test_str(self):
        feedback = Feedback(prompt=self.prompt, message_id="m", vote=LIKE)
        self.assertEqual(str(feedback), f"{self.prompt.pk} - m - like")


class TestPromptFeedbackViewPicks(FeedbackViewTestBase, TestPromptQueuedTasksMixin):
    """Test the person's pick of one of a side-by-side pair's answers, which the feedback api saves too."""

    def setUp(self):
        super().setUp()
        self.pair = ContentChoice.objects.create(
            prompt=self.prompt,
            message_id=self.message_id,
            kind=ContentChoice.Kinds.PAIR,
            question=SIDE_BY_SIDE_QUESTION,
            options=[
                {"title": "Answer 1", "content": "hi", VARIANT_KEY: "a"},
                {"title": "Answer 2", "content": "hello there", VARIANT_KEY: "b"},
            ],
            min_picks=0,
            max_picks=2,
            experiment="greetings",
        )

    def pick(self, picks: list[int], message_id: Optional[str] = None, no_opinion: bool = False) -> HttpResponse:
        """Pick these answers of the pair that a message shows, the session's answer by default."""
        answer = {
            OpenAIMessageKeys.SMARTER_MESSAGE_ID_KEY: message_id or self.message_id,
            "picks": picks,
            "no_opinion": no_opinion,
        }
        data = {"session_key": self.prompt.session_key, _InternalKeys.SMARTER_CONTENT_CHOICE_ANSWER_KEY: answer}
        response = self.post(data)
        # the pick is queued: save it, as the worker would.
        self.save_content_choices()
        return response

    def test_a_pick_is_saved_once(self):
        response = self.pick([2])
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        data = PromptChatApiFeedbackResponse.model_validate(json.loads(response.content)).data
        assert isinstance(data, PromptChatApiSmarterContentChoice)
        choice = data.smarter_content_choice
        self.assertTrue(choice.side_by_side)
        self.assertEqual((choice.status, required(choice.answer, "answer").picks), ("answered", [2]))
        self.assertNotIn(VARIANT_KEY, json.dumps(choice.model_dump(mode="json")))
        self.assertEqual(ContentChoiceAnswer.objects.get(content_choice=self.pair).picks, [2])
        again = self.pick([1])
        self.assertEqual(again.status_code, HTTPStatus.BAD_REQUEST)
        self.assertIn("already picked", json.loads(again.content)["error"]["description"])

    def test_no_opinion(self):
        response = self.pick([], no_opinion=True)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        data = PromptChatApiFeedbackResponse.model_validate(json.loads(response.content)).data
        assert isinstance(data, PromptChatApiSmarterContentChoice)
        choice = data.smarter_content_choice
        self.assertTrue(choice.allow_no_opinion)
        self.assertTrue(required(choice.answer, "answer").no_opinion)
        self.assertTrue(ContentChoiceAnswer.objects.get(content_choice=self.pair).no_opinion)

    def test_a_pick_must_fit_the_pair(self):
        response = self.pick([3])
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        self.assertFalse(ContentChoiceAnswer.objects.filter(content_choice=self.pair).exists())

    def test_a_message_without_a_pair(self):
        response = self.pick([1], message_id="no-such-message")
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_an_invalid_pick(self):
        data = {
            "session_key": self.prompt.session_key,
            _InternalKeys.SMARTER_CONTENT_CHOICE_ANSWER_KEY: {
                OpenAIMessageKeys.SMARTER_MESSAGE_ID_KEY: self.message_id
            },
        }
        self.assertError(self.post(data), HTTPStatus.BAD_REQUEST, "Check: smarter_content_choice_answer.picks.")
        self.assertFalse(ContentChoiceAnswer.objects.filter(content_choice=self.pair).exists())

    def test_a_reloaded_page_shows_the_pair(self):
        """The pair waits for its pick until the person picks, and then shows the pick, without the variants."""
        body = {"session_key": self.prompt.session_key}

        def restored() -> SmarterDictType:
            data = json.loads(self.post(body, path="/config/", view=PromptConfigView).content)["data"]
            choices = data["history"]["content_choices"]
            self.assertEqual(len(choices), 1)
            choice: SmarterDictType = choices[0]["smarter_content_choice"]
            return choice

        waiting = restored()
        self.assertEqual((waiting["status"], waiting["side_by_side"]), ("waiting", True))
        self.assertNotIn(VARIANT_KEY, json.dumps(waiting))
        self.pick([])
        answered = restored()
        self.assertEqual((answered["status"], answered["answer"]["picks"]), ("answered", []))


VISITOR_ID = "a1B2c3D4e5F6g7H8i9J0kL"
"""A visitor's random id, as the chat makes it."""


class TestPromptFeedbackViewProfiles(FeedbackViewTestBase, TestVisitorQueuedTasksMixin):
    """Test the profiles of visitors who agree to them, through the configuration and feedback apis."""

    def setUp(self):
        super().setUp()
        LLMClient.objects.filter(pk=self.llmclient.pk).update(profile={"enabled": True})
        self.llmclient.refresh_from_db()
        self.addCleanup(Visitor.objects.filter(llmclient=self.llmclient).delete)

    def config(self, visitor_id: Optional[str] = VISITOR_ID) -> SmarterDictType:
        """The session's configuration, as the chat asks for it, with the visitor's id when they agreed."""
        headers = {VISITOR_HEADER: visitor_id} if visitor_id else {}
        body = {"session_key": self.prompt.session_key}
        response = self.post(body, path="/config/", view=PromptConfigView, headers=headers)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        return json.loads(response.content)["data"]

    def forget(self, visitor_id: Optional[str] = VISITOR_ID) -> HttpResponse:
        """Ask the LLMClient to forget the visitor."""
        headers = {VISITOR_HEADER: visitor_id} if visitor_id else {}
        data = {"session_key": self.prompt.session_key, _InternalKeys.SMARTER_FORGET_ME_KEY: True}
        return self.post(data, headers=headers)

    def test_the_configuration_says_that_the_llmclient_profiles(self):
        data = self.config()
        self.assertEqual(data["llmclient"]["feedback"], {"buttons": True, "swipe": False, "profile": True})

    def test_the_configuration_says_that_an_llmclient_that_only_remembers_keeps_visitors(self):
        """The chat offers "forget me" for an LLMClient that remembers facts without keeping profiles."""
        LLMClient.objects.filter(pk=self.llmclient.pk).update(profile=None, memory={"enabled": True})
        self.llmclient.refresh_from_db()
        data = self.config()
        self.assertEqual(data["llmclient"]["feedback"], {"buttons": True, "swipe": False, "profile": True})

    def test_the_configuration_links_a_visitor_who_agreed(self):
        self.config(None)
        self.assertFalse(Visitor.objects.filter(llmclient=self.llmclient).exists())
        self.config()
        visitor = Visitor.objects.get(llmclient=self.llmclient)
        self.prompt.refresh_from_db()
        self.assertEqual(self.prompt.visitor, visitor)

    def test_a_vote_links_a_visitor_who_agreed_and_counts_their_profile(self):
        data = {"session_key": self.prompt.session_key, **self.feedback(LIKE)}
        response = self.post(data, headers={VISITOR_HEADER: VISITOR_ID})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        self.prompt.refresh_from_db()
        visitor = required(self.prompt.visitor, "visitor")
        self.visitor_tasks["count_visitor_profile"].delay.assert_called_with(visitor.pk)

    def test_a_vote_without_consent_counts_no_profile(self):
        self.visitor_tasks["count_visitor_profile"].delay.reset_mock()
        response = self.vote(LIKE)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        self.visitor_tasks["count_visitor_profile"].delay.assert_not_called()

    def test_forget_me(self):
        self.config()
        visitor = Visitor.objects.get(llmclient=self.llmclient)
        VisitorPreference.objects.create(visitor=visitor, trait="tone", value="warm", likes=1)
        self.vote(LIKE)
        response = self.forget()
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        result = PromptChatApiFeedbackResponse.model_validate(json.loads(response.content))
        self.assertEqual(result.model_dump(mode="json")["data"], {"smarter_forgotten": True})
        self.assertFalse(Visitor.objects.filter(llmclient=self.llmclient).exists())
        self.assertFalse(VisitorPreference.objects.filter(visitor_id=visitor.pk).exists())
        # the session and its votes stay.
        self.prompt.refresh_from_db()
        self.assertIsNone(self.prompt.visitor)
        self.assertEqual(self.votes(), [(self.message_id, LIKE)])
        # there is nothing left to forget.
        data = json.loads(self.forget().content)["data"]
        self.assertEqual(data, {"smarter_forgotten": False})

    def test_forget_me_after_the_llmclient_stops_profiling(self):
        """A visitor can always be forgotten, whatever the LLMClient's settings are now."""
        self.config()
        LLMClient.objects.filter(pk=self.llmclient.pk).update(profile=None, feedback_buttons=False)
        self.llmclient.refresh_from_db()
        data = json.loads(self.forget().content)["data"]
        self.assertEqual(data, {"smarter_forgotten": True})

    def test_forget_me_without_the_visitor(self):
        self.config()
        data = json.loads(self.forget(None).content)["data"]
        self.assertEqual(data, {"smarter_forgotten": False})
        self.assertTrue(Visitor.objects.filter(llmclient=self.llmclient).exists())

    def test_an_invalid_request_to_forget(self):
        data = {"session_key": self.prompt.session_key, _InternalKeys.SMARTER_FORGET_ME_KEY: False}
        response = self.post(data, headers={VISITOR_HEADER: VISITOR_ID})
        self.assertError(response, HTTPStatus.BAD_REQUEST, "forget")
