"""
The counter that turns a visitor's votes into preference rows.

:class:`ProfileCounter` holds one visitor's likes and dislikes of each trait's value while
:mod:`~smarter.apps.backoffice.visitor.profiles.counting` feeds it their votes. For each voted answer, it counts:

- **the content's traits**: it splits the answer into its text, images and charts
  (:mod:`smarter.apps.backoffice.visitor.dossiers`), finds each piece's dossier, and counts each of its labels once as liked or
  disliked. A dossier that hasn't been analyzed is analyzed now, at most :data:`MAXIMUM_ANALYSES` per count, so that a
  count stays quick; the rest wait for the next vote, and their traits are counted then.
- **the tool calls' choices**: the parameters of the tools that wrote the answer which name a choice
  (:mod:`~smarter.apps.backoffice.visitor.profiles.tools`), for the tools that count.

It writes nothing. :meth:`ProfileCounter.preferences` returns unsaved
:class:`~smarter.apps.backoffice.visitor.models.VisitorPreference` rows, one per trait and value, for the caller to save.
"""

from collections import Counter
from typing import Optional

from smarter_types.messages import SmarterThreadMessage

from smarter.apps.backoffice.prompt.models import Prompt, PromptToolCall
from smarter.apps.backoffice.visitor.dossiers import (
    content_key,
    contents_of,
    dossier_for,
)
from smarter.apps.backoffice.visitor.models import (
    ContentDossier,
    Visitor,
    VisitorPreference,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient

from .threads import answering_message_ids
from .tools import is_ranked, tool_choices

MAXIMUM_ANALYSES = 10
"""The most dossiers that one count analyzes.

The rest wait for the visitor's next vote, so that a count is quick.
"""


class ProfileCounter:
    """
    Counts one visitor's likes and dislikes of traits, one vote at a time.

    :param visitor: The visitor.
    """

    def __init__(self, visitor: Visitor):
        self.visitor = visitor
        llmclient: LLMClient = visitor.llmclient
        settings = llmclient.profile_settings()
        self.ranked_tools: list[str] = settings.rankedTools if settings is not None else []
        self.likes: Counter[tuple[str, str]] = Counter()
        self.dislikes: Counter[tuple[str, str]] = Counter()
        self.analyses_left = MAXIMUM_ANALYSES

    def count(self, trait: str, value: str, liked: bool) -> None:
        """
        Count one vote on one trait's value.

        :param trait: The trait.
        :param value: Its value.
        :param liked: Whether the vote is a like.
        """
        key = (trait[:255], value[:255])
        if liked:
            self.likes[key] += 1
        else:
            self.dislikes[key] += 1

    def dossier(self, prompt: Prompt, kind: str, value: str) -> Optional[ContentDossier]:
        """
        Return a piece of content's dossier, analyzing it while this count may still analyze.

        :param prompt: The chat session of the vote.
        :param kind: The content's kind.
        :param value: The content.
        :returns: The dossier.
        """
        key = content_key(kind, value)
        analyzed = ContentDossier.objects.filter(
            llmclient=prompt.llmclient, content_key=key, analyzed_at__isnull=False
        ).exists()
        dossier = dossier_for(prompt, kind, value, analyze_now=self.analyses_left > 0)
        # only a dossier that this count analyzed costs an analysis.
        if not analyzed and dossier is not None and dossier.analyzed_at is not None:
            self.analyses_left -= 1
        return dossier

    def count_content(self, prompt: Prompt, text: str, liked: bool) -> None:
        """
        Count a vote on an answer's content: the traits of its text, images and charts.

        :param prompt: The chat session of the vote.
        :param text: The answer.
        :param liked: Whether the vote is a like.
        """
        contents = contents_of(text)
        pieces: list[tuple[str, str]] = []
        if contents.text:
            pieces.append((ContentDossier.Kinds.TEXT.value, contents.text))
        for url in contents.images:
            pieces.append((ContentDossier.Kinds.IMAGE.value, url))
        for source in contents.charts:
            pieces.append((ContentDossier.Kinds.CHART.value, source))
        for kind, value in pieces:
            dossier = self.dossier(prompt, kind, value)
            if dossier is None or dossier.analyzed_at is None:
                continue
            for trait, values in dossier.traits.items():
                for trait_value in values:
                    self.count(trait, trait_value, liked)

    def count_tool_calls(
        self, prompt: Prompt, messages: list[SmarterThreadMessage], message_id: str, liked: bool
    ) -> None:
        """
        Count a vote on the parameters of the tool calls that wrote an answer.

        :param prompt: The chat session of the vote.
        :param messages: The session's thread.
        :param message_id: The answer's id.
        :param liked: Whether the vote is a like.
        """
        calling_ids = answering_message_ids(messages, message_id)
        if not calling_ids:
            return
        tool_calls = PromptToolCall.objects.filter(prompt=prompt, message_id__in=calling_ids)
        for tool_call in tool_calls:
            if not is_ranked(tool_call, self.ranked_tools):
                continue
            for trait, value in tool_choices(tool_call):
                self.count(trait, value, liked)

    def preferences(self) -> list[VisitorPreference]:
        """
        Return the counts as the visitor's profile.

        :returns: One unsaved row per trait and value.
        """
        keys = set(self.likes) | set(self.dislikes)
        rows: list[VisitorPreference] = []
        for trait, value in sorted(keys):
            row = VisitorPreference(
                visitor=self.visitor,
                trait=trait,
                value=value,
                likes=self.likes[(trait, value)],
                dislikes=self.dislikes[(trait, value)],
            )
            rows.append(row)
        return rows


__all__ = [
    "MAXIMUM_ANALYSES",
    "ProfileCounter",
]
