"""
Record :class:`~smarter.apps.backoffice.guardrail.models.GuardrailEvent` rows: the audit trail of guardrails.

For the ``pii`` and ``secrets`` categories, the excerpt is masked, so that the event does not
store the personal data or secret that the guardrail detected: personal data keeps its last
four characters, and secrets only their length.
"""

from typing import TYPE_CHECKING, Optional
from uuid import UUID

from django.db.models import QuerySet
from django.utils import timezone

from smarter.apps.backoffice.guardrail.models import (
    Guardrail,
    GuardrailCategory,
    GuardrailEvent,
)
from smarter.apps.backoffice.provider.services.text_completion.contracts import (
    GuardrailFinding,
    GuardrailStage,
)
from smarter.lib import logging
from smarter.lib.django.waffle.switches import SmarterWaffleSwitches

from .visibility import reviewable_events

if TYPE_CHECKING:
    from smarter.apps.backoffice.proxy.models import Proxy
    from smarter.apps.core.account.models import Account, User
    from smarter.apps.frontoffice.llmclient.models import LLMClient

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.GUARDRAIL_LOGGING])

MAX_EXCERPT_LENGTH = 500
"""The most characters of an event's excerpt."""

MAX_EXCERPT_MATCHES = 10
"""The most matches that an event's excerpt lists."""


def mask(text: str, category: str) -> str:
    """
    Mask a match, for an event's excerpt.

    :param text: The matched text.
    :param category: The guardrail's category.
    :returns: For secrets, only the length; for personal data, the last four characters;
        otherwise the text.
    """
    if category == GuardrailCategory.SECRETS:
        return f"[{len(text)} characters]"
    if category == GuardrailCategory.PII:
        return "*" * max(len(text) - 4, 4) + (text[-4:] if len(text) >= 8 else "")
    return text


def excerpt(finding: GuardrailFinding, segment_text: Optional[str]) -> Optional[str]:
    """
    Return what an event quotes of the text that triggered the guardrail.

    It lists the finding's matches, or, if the strategy doesn't locate them, quotes the segment. For the ``pii`` and
    ``secrets`` categories it is masked: see :func:`mask`.

    :param finding: The finding.
    :param segment_text: The text of the segment that the finding is about.
    :returns: At most :data:`MAX_EXCERPT_LENGTH` characters, or None if there are no matches and the segment is empty.
    """
    if finding.matches:
        parts = []
        for match in finding.matches[:MAX_EXCERPT_MATCHES]:
            masked_text = mask(match.text, finding.category)
            if match.label:
                parts.append(f"{match.label}: {masked_text}")
            else:
                parts.append(masked_text)
        joined = "; ".join(parts)
        return joined[:MAX_EXCERPT_LENGTH]
    if not segment_text:
        return None
    if finding.category in (GuardrailCategory.PII, GuardrailCategory.SECRETS):
        return f"[{len(segment_text)} characters]"
    return segment_text[:MAX_EXCERPT_LENGTH]


def stage_name(stage: GuardrailStage) -> str:
    """
    Return the name that a Guardrail has for a stage of the pipeline.

    :param stage: The pipeline's stage.
    :returns: ``input``, ``output``, ``tool``, ``definition`` or ``arguments``.
    """
    if stage == GuardrailStage.PRE:
        return "input"
    if stage == GuardrailStage.TOOL:
        return "tool"
    if stage == GuardrailStage.DEFINITION:
        return "definition"
    if stage == GuardrailStage.ARGUMENTS:
        return "arguments"
    return "output"


def record_event(  # pylint: disable=too-many-arguments
    *,
    guardrail: Guardrail,
    stage: GuardrailStage,
    disposition: str,
    finding: Optional[GuardrailFinding] = None,
    segment_text: Optional[str] = None,
    error: Optional[str] = None,
    llmclient: Optional["LLMClient"] = None,
    session_key: Optional[str] = None,
    proxy: Optional["Proxy"] = None,
    account: Optional["Account"] = None,
    key_id: Optional[UUID] = None,
) -> Optional[GuardrailEvent]:
    """
    Record a guardrail event.

    A failure to record is logged, and does not fail the prompt.

    :param guardrail: The guardrail.
    :param stage: Which side of the model call it ran on.
    :param disposition: What it did.
    :param finding: What it found, or None for a failure.
    :param segment_text: The text of the segment that the finding is about, for the excerpt.
    :param error: Why it failed to run, if it did.
    :param llmclient: The LLMClient of the prompt, if any.
    :param session_key: The session key of the prompt, if any.
    :param proxy: The Proxy that relayed the request, if any.
    :param account: The account of the Proxy's caller.
    :param key_id: The key_id of the Smarter API key that sent the Proxy's request, or None.
    :returns: The event, or ``None`` if it could not be recorded.
    """
    try:
        return GuardrailEvent.objects.create(
            guardrail=guardrail if guardrail.pk else None,
            guardrail_name=guardrail.name,
            llmclient=llmclient if getattr(llmclient, "pk", None) else None,
            session_key=session_key,
            proxy=proxy if getattr(proxy, "pk", None) else None,
            account=account if getattr(account, "pk", None) else None,
            key_id=key_id,
            stage=stage_name(stage),
            category=guardrail.category,
            strategy=guardrail.strategy,
            action=guardrail.action,
            mode=guardrail.mode,
            disposition=disposition,
            severity=guardrail.severity,
            confidence=finding.confidence if finding else None,
            excerpt=excerpt(finding, segment_text) if finding else None,
            rationale=finding.rationale if finding else None,
            error=error,
        )
    except Exception as e:  # pylint: disable=broad-exception-caught
        logger.error("Could not record an event of guardrail '%s': %s", guardrail.name, e, exc_info=True)
        return None


def review_events(events: QuerySet[GuardrailEvent], user: "User") -> int:
    """
    Mark events as reviewed, with who reviewed them, and when.

    Only the events that the user may review are marked
    (:func:`~smarter.apps.backoffice.guardrail.services.visibility.reviewable_events`): those of an account that they
    administer, or any for a superuser. An event that was already reviewed keeps its first reviewer. The rows are
    updated in the database, so no model signals are sent.

    :param events: The events. The others are left as they are.
    :param user: Who reviewed them.
    :returns: The number of events that were not reviewed yet, and now are.
    """
    unreviewed = reviewable_events(user, events).filter(reviewed=False)
    retval = unreviewed.update(reviewed=True, reviewed_by=user, reviewed_at=timezone.now())
    logger.info("user %s marked %s guardrail event(s) as reviewed.", user.pk, retval)
    return retval


__all__ = ["excerpt", "mask", "record_event", "review_events", "stage_name"]
