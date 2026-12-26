"""
List the Smarter Extensions that are available to the user's app, for inclusion in every system prompt (ADR-052).

An app uses an Extension for a capability that no SAM kind provides, such as ``weather`` for a forecast. The platform's
operator decides which Extensions to install, so the list is read from the platform rather than from the project's
guidance.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.models import Extension
from smarter.apps.core.account.models import Account

NO_EXTENSIONS = "(None are installed.)"
"""The placeholder that the LLM receives when no Extensions are available to the user's account."""


def extensions_text(account: Optional[Account]) -> str:
    """
    List the installed Extensions that an account is permitted to use.

    :param account: The user's account.
    :returns: One line for each Extension, with its description and its slug, which is the value to list in an
        LLMClient's ``spec.extensions``. Extensions that the operator has disabled are included, and marked as such.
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
