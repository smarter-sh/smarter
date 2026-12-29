"""
The lookup of an LLMClient that another resource refers to by name.

The harnesses of an Orchestrator (:doc:`ADR-037 </adr/037-orchestration-runtime>`) and the agents of an LLMClient
(``spec.config.agents``) refer to LLMClients in the same way: by a name, which is resolved for the owner of the
referring resource, or by a name and the number of the account that the LLMClient belongs to.
"""

from typing import Optional

from smarter.apps.core.account.hierarchy.sharing import resolve_by_name_or_none
from smarter.apps.core.account.models import User, UserProfile

from .models import LLMClient


def find_llmclient(
    name: str, account_number: Optional[str], user_profile: Optional[UserProfile], reader: Optional[User]
) -> Optional[LLMClient]:
    """
    Return the LLMClient that a resource refers to.

    Without ``account_number``, the name is resolved for ``user_profile``, nearest scope first
    (:func:`~smarter.apps.core.account.hierarchy.sharing.resolve_by_name`). With it, the LLMClient must belong to that
    account, and ``reader`` must be able to read it.

    :param name: The LLMClient's name.
    :param account_number: The number of the account that the LLMClient belongs to, or None.
    :param user_profile: The profile of the owner of the referring resource. Used only without ``account_number``.
    :param reader: The user who must be able to read the LLMClient, usually the owner. Used only with
        ``account_number``.
    :returns: The LLMClient, or None if there is none, or the reader may not read it. The caller can't distinguish the
        two cases, so that the existence of an LLMClient in another account isn't disclosed.
    """
    if account_number is None:
        if user_profile is None:
            return None
        nearest: Optional[LLMClient] = resolve_by_name_or_none(
            LLMClient.objects, name, user_profile  # type: ignore[arg-type]
        )
        return nearest
    if reader is None:
        return None
    named = LLMClient.objects.filter(user_profile__account__account_number=account_number, name=name)
    readable = named.with_read_permission_for(reader)  # type: ignore[attr-defined]
    llmclient: Optional[LLMClient] = readable.first()
    return llmclient


__all__ = ["find_llmclient"]
