"""Find the Smarter account's own LLMClients, which the platform prompts."""

from typing import Optional

from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.frontoffice.llmclient.models import LLMClient


def smarter_llmclient(name: str) -> Optional[LLMClient]:
    """
    Return an LLMClient of the Smarter account, by name, e.g. a staff-only one that the platform prompts.

    :param name: e.g. :data:`~smarter.apps.frontoffice.doodle.const.EDITOR_LLMCLIENT`.
    :returns: The LLMClient, or ``None`` if the example manifests that declare it aren't loaded.
        A missing LLMClient isn't cached, so it is found as soon as they are.
    :rtype: Optional[LLMClient]
    """
    account = smarter_cached_objects.smarter_account
    try:
        llmclient = LLMClient.get_cached_object(name=name, account=account)
    except LLMClient.DoesNotExist:
        return None
    return llmclient


__all__ = ["smarter_llmclient"]
