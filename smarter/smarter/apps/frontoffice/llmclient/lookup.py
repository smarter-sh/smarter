"""
Find the LLMClient that another resource names: by its name, and the account that it belongs to, if that is given.

An Orchestrator's harnesses (ADR-037) and an LLMClient's agents (``spec.config.agents``) name LLMClients the same way:
by name in the owner's account tree, nearest first, or by name in another account, e.g. a department's, which the
owner must be able to read.
"""

from typing import Optional

from smarter.apps.core.account.hierarchy.sharing import resolve_by_name_or_none
from smarter.apps.core.account.models import User, UserProfile

from .models import LLMClient


def find_llmclient(
    name: str, account_number: Optional[str], user_profile: Optional[UserProfile], reader: Optional[User]
) -> Optional[LLMClient]:
    """
    Return the LLMClient that a resource names.

    Without ``account_number``, it is the nearest LLMClient of that name in ``user_profile``'s account tree
    (:func:`~smarter.apps.core.account.hierarchy.sharing.resolve_by_name`). With it, it is the LLMClient of that name in
    that account, if ``reader`` may read it.

    :param name: The LLMClient's name.
    :param account_number: The account that it belongs to, or None for the nearest in the owner's tree.
    :param user_profile: The profile of the owner of the resource that names it.
    :param reader: The user who must be able to read an LLMClient of another account, usually the owner.
    :returns: The LLMClient, or None if there is none, or the reader may not read it. The two cases look alike, so that
        a name in another account is never disclosed.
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
