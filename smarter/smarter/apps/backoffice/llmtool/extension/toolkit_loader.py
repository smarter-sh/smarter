"""Load the tools of an LLMClient's Extensions for a prompt.

:mod:`smarter.apps.backoffice.llmtool.toolkit_loaders` lists this loader (ADR-050).
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.toolkit import ToolkitHost
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .toolkit import ExtensionToolkit

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.EXTENSION_LOGGING])


def load_toolkit(host: ToolkitHost) -> Optional[ExtensionToolkit]:
    """
    Load the tools of the prompt's LLMClient's Extensions.

    The LLMClient's Extensions, listed in its manifest's ``spec.extensions``, are loaded into an
    :class:`~smarter.apps.backoffice.llmtool.extension.toolkit.ExtensionToolkit`. An Extension that is disabled, not
    available to the LLMClient's account, or whose code doesn't load, is skipped, and reported in the chat.

    :param host: The prompt's harness.
    :returns: The toolkit, or None for a prompt whose LLMClient has no Extensions.
    """
    # imported here: the LLMClient models import the plugins, which import the harness's packages.
    # pylint: disable=import-outside-toplevel
    from smarter.apps.frontoffice.llmclient.models import LLMClientExtensions

    prompt = host.prompt
    if prompt is None or prompt.llmclient is None:
        return None
    llmclient = prompt.llmclient
    extensions = LLMClientExtensions.extensions_for(llmclient)
    if not extensions:
        return None
    logger.debug("loading extensions: %s", [extension.slug for extension in extensions])
    account = None
    if llmclient.user_profile is not None:
        account = llmclient.user_profile.account
    toolkit = ExtensionToolkit(
        extensions,
        account=account,
        user_profile=host.user_profile,
        llmclient=llmclient,
    ).load()
    if toolkit.loaded:
        names = ", ".join(extension.slug for extension in toolkit.loaded)
        host.append_note(f"Smarter added the tools of these extensions: {names}")
    for slug, error in toolkit.errors.items():
        host.append_error(f"Smarter could not use the {slug} extension: {error}")
    return toolkit


__all__ = ["load_toolkit"]
