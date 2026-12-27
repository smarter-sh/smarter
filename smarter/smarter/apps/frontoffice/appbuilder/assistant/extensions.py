"""
Installed Extensions: how App Builder learns which additional tools this platform offers.

A Smarter Extension is a Python package that adds tools to Smarter, such as a tool that returns the weather forecast. An LLMClient can
use the tools of any Extension that is installed on its platform. The operator of each platform chooses which Extensions to install,
so the list of Extensions differs from platform to platform. App Builder needs the list for its own platform, so that it plans only
with Extensions that exist there (ADR-052).

**How it works**

:func:`extensions_text` reads the installed Extensions from the database, and lists the Extensions that the user's account may use.
``ProjectContext.instructions()``, in ``context.py``, injects the list into the system prompt, the instructions that the LLM gets with
every message. For example:

.. code-block:: text

   - `weather`: The weather forecast for any city.
   - `translate`: Translates text. (Turned off: the platform's operator must turn it on first.)

Each line begins with the Extension's slug, e.g. ``weather``. To give an LLMClient the tools of an Extension, App Builder adds the slug
to ``spec.extensions`` in the LLMClient's manifest.

The list includes the Extensions that the operator has turned off, so that App Builder can tell the user to ask the operator to turn
one on.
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
