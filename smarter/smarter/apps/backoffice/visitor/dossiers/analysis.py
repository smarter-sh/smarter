"""
A dossier's analysis: once per piece of content, whoever votes on it, journaled and charged to the LLMClient's owner.

:func:`dossier_for` is the entry point. It finds or creates the dossier of a piece of content and, when asked, analyzes
it. Two votes on the same content can be counted by two workers at the same moment, so the analysis runs inside a lock
on the dossier's row: the first worker analyzes, the second waits on the lock, then finds the dossier analyzed and uses
its labels, and the content is paid for once.

:func:`analyze` describes the content by its kind:

- **a chart** by the first keyword of its source, without an LLM.
- **an image** by its site, from its url, and by the analyst's subject, style, mood and quality.
- **a text** by the analyst's tone, voice, length, format, topic and reading level.

The analyst's reply passes through :func:`~smarter.apps.backoffice.visitor.dossiers.vocabulary.labels_from`, so only the fixed
labels reach the dossier. When the analyst fails, the dossier is still marked analyzed, with whatever the url gave, so
that a failure costs one call and is not retried on every vote.

:func:`charge_analysis` records each call the way a Guardrail's LLM judge is recorded
(:mod:`smarter.apps.core.account.billing.model_calls`): a journal entry under the chat session whose vote asked for the analysis, and
a charge of its tokens to the LLMClient, the Provider, the LLMClient's owner and their account, so that profiles cost
whoever turned them on.
"""

from typing import Optional

from django.db import transaction
from django.utils import timezone

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.visitor.models import ContentDossier
from smarter.apps.core.account.billing.model_calls import (
    charge_model_call,
    journal_model_call,
    token_usage_document,
)
from smarter.apps.core.journal.enum import SmarterJournalThings
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .analyst import (
    AnalysisUsage,
    DossierAnalysisError,
    analysis_completion,
    image_messages,
    text_messages,
)
from .content import content_key
from .image_urls import site_of
from .vocabulary import IMAGE_LABELS, TEXT_LABELS, chart_traits, labels_from

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


def charge_analysis(prompt: Prompt, dossier: ContentDossier, usage: AnalysisUsage) -> None:
    """
    Journal and charge an analysis, under the chat session whose vote asked for it.

    :param prompt: The chat session.
    :param dossier: The dossier that the analysis is for.
    :param usage: The analysis's tokens and Provider.
    """
    llmclient: LLMClient = prompt.llmclient
    owner = llmclient.user_profile
    journal_key = journal_model_call(
        sender=charge_analysis,
        thing=SmarterJournalThings.PROMPT,
        resource_locator=prompt.record_locator,
        user_id=owner.user_id,  # type: ignore[attr-defined]
        request={"provider": usage.provider, "model": usage.model, "dossier": dossier.kind},
        response={"usage": token_usage_document(usage.prompt_tokens, usage.completion_tokens, usage.total_tokens)},
    )
    locators = [
        llmclient.record_locator,
        usage.provider_locator,
        owner.record_locator,
        owner.account.record_locator,
    ]
    charge_model_call(
        locators,
        usage.prompt_tokens,
        usage.completion_tokens,
        usage.total_tokens,
        provider=usage.provider,
        model=usage.model,
        journal_key=journal_key,
    )


def analyze(prompt: Prompt, dossier: ContentDossier, value: str) -> None:
    """
    Describe a piece of content in its dossier, and mark the dossier analyzed.

    A chart needs no LLM. A text and an image are labeled by one, whose call is charged. An image whose analysis
    fails keeps the site that it comes from, so that each piece of content costs one call at most.

    :param prompt: The chat session whose vote asked for the analysis.
    :param dossier: The dossier, not yet analyzed.
    :param value: The text, the image's url, or the chart's source.
    """
    traits: dict[str, list[str]] = {}
    if dossier.kind == ContentDossier.Kinds.CHART:
        traits = chart_traits(value)
    elif dossier.kind == ContentDossier.Kinds.IMAGE:
        site = site_of(value)
        if site is not None:
            traits["site"] = [site]
        try:
            reply, usage = analysis_completion(prompt.llmclient, image_messages(value))
        except DossierAnalysisError as e:
            logger.warning("dossier %s: %s", dossier.pk, e)
        else:
            charge_analysis(prompt, dossier, usage)
            traits.update(labels_from(reply, IMAGE_LABELS))
    else:
        try:
            reply, usage = analysis_completion(prompt.llmclient, text_messages(value))
        except DossierAnalysisError as e:
            logger.warning("dossier %s: %s", dossier.pk, e)
        else:
            charge_analysis(prompt, dossier, usage)
            traits = labels_from(reply, TEXT_LABELS)
    dossier.traits = traits
    dossier.analyzed_at = timezone.now()
    dossier.save(update_fields=["traits", "analyzed_at", "updated_at"])
    logger.info("dossier %s: analyzed its %s, %s labels", dossier.pk, dossier.kind, len(traits))


def dossier_for(prompt: Prompt, kind: str, value: str, analyze_now: bool) -> Optional[ContentDossier]:
    """
    Return the dossier of a piece of the LLMClient's content, creating it, and analyzing it if asked.

    :param prompt: The chat session whose vote asks for it.
    :param kind: A :class:`~smarter.apps.backoffice.visitor.models.ContentDossier.Kinds` value.
    :param value: The text, the image's url, or the chart's source.
    :param analyze_now: Whether to analyze a dossier that isn't analyzed yet.
    :returns: The dossier, which may still wait for its analysis.
    """
    key = content_key(kind, value)
    url = value if kind == ContentDossier.Kinds.IMAGE else ""
    dossier, _ = ContentDossier.objects.get_or_create(
        llmclient=prompt.llmclient, content_key=key, defaults={"kind": kind, "url": url[:2048]}
    )
    if dossier.analyzed_at is None and analyze_now:
        # two votes on the same content, counted by two workers at once, must not both pay for its analysis. The
        # first locks the dossier's row until it has analyzed it; the second waits for the lock, then finds the
        # dossier analyzed, and uses the first one's labels.
        with transaction.atomic():
            dossier = ContentDossier.objects.select_for_update().get(pk=dossier.pk)
            if dossier.analyzed_at is None:
                analyze(prompt, dossier, value)
    return dossier


__all__ = [
    "analyze",
    "charge_analysis",
    "dossier_for",
]
