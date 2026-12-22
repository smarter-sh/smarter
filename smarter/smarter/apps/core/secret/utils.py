"""Secret Utilities."""

from typing import Optional

from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.secret.models import Secret


def resolve_secret(name: str, user_profile: UserProfile) -> Optional[Secret]:
    """
    The Secret that a resource's owner means by ``name``, when the resource sends it to a url of its owner's choosing.

    Their own Secret, else one of their own account's that they may manage: an account's administrators and staff may
    name the account's Secrets, other users only their own. Unlike other references, a Secret is never resolved through
    the account tree (:func:`smarter.apps.core.account.utils.hierarchy.resolve_by_name`), and never in another account, not
    even for a superuser, who manages them all: a resource could otherwise send another account's credential, e.g. the
    platform's provider api keys, to a url of its owner's choosing. It is the narrower of the resolvers'
    scopes, local and enclosing only (:doc:`ADR-043 </adr/043-name-resolution>`, rule 6). See
    :class:`smarter.apps.core.secret.models.SecretQuerySet`.

    :param name: The Secret's name.
    :param user_profile: The profile that owns the resource that names it.
    :returns: The Secret, or ``None`` if the profile may use none of that name. Ties go to the most recently updated.
    :rtype: Optional[Secret]
    """
    own = Secret.objects.filter(name=name, user_profile=user_profile).first()
    if own is not None:
        return own
    same_account = Secret.objects.filter(name=name, user_profile__account_id=user_profile.account_id)  # type: ignore[attr-defined]
    manageable = same_account.with_read_permission_for(user_profile.user)  # type: ignore[attr-defined]
    retval: Optional[Secret] = manageable.order_by("-updated_at").first()
    return retval


__all__ = ["resolve_secret"]
