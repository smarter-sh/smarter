"""
The user profile that a signed-in user has chosen for their web console session.

A user can belong to several accounts, with one :class:`~smarter.apps.core.account.models.UserProfile` in each. An
example is a student who is enrolled in two courses at the same time. The platform must know in which account the user
is working. By default, it is that of the newest profile. The user can choose another with **Change Profile** in the
user menu.

**How it works**

1. Choosing a profile stores its id in the Django session, under :data:`SELECTED_USER_PROFILE_SESSION_KEY`.
2. For each request, :class:`~smarter.apps.core.account.middleware.console.SmarterUserProfileSelectionMiddleware` copies
   the id into :data:`selected_user_profile_id`.
3. The functions that find a user's profile or account from the user alone return the chosen profile, through
   :meth:`UserProfile.get_selected_object() <smarter.apps.core.account.models.UserProfile.get_selected_object>`. They
   are :meth:`UserProfile.get_cached_object(user=...) <smarter.apps.core.account.models.UserProfile.get_cached_object>`
   and :func:`~smarter.apps.core.account.caching.get_cached_account_for_user`.

This module must not import Django models, because both the models and the middleware import it.
"""

from contextvars import ContextVar
from typing import Optional

SELECTED_USER_PROFILE_SESSION_KEY = "smarter_user_profile_id"
"""The key of the Django session under which the id of the chosen user profile is stored."""

selected_user_profile_id: ContextVar[Optional[int]] = ContextVar("smarter_selected_user_profile_id", default=None)
"""
The id of the user profile that the user of the current request has chosen, or None.

:class:`~smarter.apps.core.account.middleware.console.SmarterUserProfileSelectionMiddleware` sets it for the duration of
each request. The id isn't proof of access: :meth:`UserProfile.get_selected_object()
<smarter.apps.core.account.models.UserProfile.get_selected_object>` ignores it if the profile doesn't belong to the user
in question.
"""
