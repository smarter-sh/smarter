"""The lookup of the Smarter account's own LLMClients, which features of the platform prompt."""

from typing import Optional

from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.frontoffice.llmclient.models import LLMClient


def smarter_llmclient(name: str) -> Optional[LLMClient]:
    """
    Return the LLMClient of the Smarter account that has a name.

    The example manifests that ``manage.py initialize_platform`` loads declare these LLMClients. A missing LLMClient
    isn't cached, so it is found as soon as it is loaded.

    :param name: The name, e.g. :data:`~smarter.apps.frontoffice.doodle.const.EDITOR_LLMCLIENT`.
    :returns: The LLMClient, or None if the Smarter account has none with the name.
    """
    account = smarter_cached_objects.smarter_account
    try:
        llmclient = LLMClient.get_cached_object(name=name, account=account)
    except LLMClient.DoesNotExist:
        return None
    return llmclient


__all__ = ["smarter_llmclient"]
