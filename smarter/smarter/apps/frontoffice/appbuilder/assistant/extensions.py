"""
The Smarter Extensions that a person's app can use, which App Builder's LLM reads in every prompt (ADR-052).

An Extension is what an app uses when no SAM kind does the job, e.g. ``weather`` for a forecast. Which ones there are is
the platform's operator's choice, so App Builder reads them from this platform rather than from its guidance.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.models import Extension
from smarter.apps.core.account.models import Account

NO_EXTENSIONS = "(None are installed.)"
"""What the LLM reads when the platform has no Extension for the person's account."""


def extensions_text(account: Optional[Account]) -> str:
    """
    Describe the Extensions that an account may use.

    :param account: The person's account.
    :returns: A line for each: its slug, which an LLMClient's ``spec.extensions`` lists, and what it does.
    """
    lines = []
    for extension in Extension.objects.filter(installed_version__isnull=False).order_by("slug"):
        if not extension.is_available_to(account):
            continue
        line = f"- `{extension.slug}`: {extension.description or extension.display_name}"
        if not extension.enabled:
            line = f"{line} (Turned off: the platform's operator must turn it on first.)"
        lines.append(line)
    return "\n".join(lines) or NO_EXTENSIONS


__all__ = ["NO_EXTENSIONS", "extensions_text"]
