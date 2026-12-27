"""
The UserProfile model: a person's membership of an account, and their settings there.

Django's ``User`` is a person who can sign in, and an :class:`~smarter.apps.core.account.models.Account` is a container
for users who belong together: a company, a department, a class section, or any other organizational unit. A UserProfile
joins the two, and most of the platform works with it rather than with either of them:
resources, permissions, budgets and charges all refer to one.

**What it provides**

- :class:`UserProfile`: one person in one account.
- :func:`user_administers_account`: whether a user manages every resource of an account.
- :func:`active_language`: the language of the current request, which a new profile stores.
- :class:`SmarterBaseModelManager` and :class:`SmarterBaseQuerySetWithPermissions`: the ``objects`` of UserProfile, and
  the base classes of the ones that owned resources have
  (:mod:`~smarter.apps.core.account.models.metadata_with_ownership`).

**How it works**

Jane signs up, and a UserProfile is created for her in the default account. Later, a university adds her to its own
account, so she has two. The web console's user menu lets her choose the profile to work as.
:meth:`~smarter.apps.core.account.models.user_profile.lookups.UserProfileLookups.get_cached_object`, called with only
her user, returns that profile for the rest of the request, and her newest profile when she hasn't chosen one.

**The modules**

- :mod:`~smarter.apps.core.account.models.user_profile.administrators`: who administers an account.
- :mod:`~smarter.apps.core.account.models.user_profile.image`: where a user's image is stored.
- :mod:`~smarter.apps.core.account.models.user_profile.language`: the language of a new profile.
- :mod:`~smarter.apps.core.account.models.user_profile.lookups`: the cached lookups, which UserProfile inherits.
- :mod:`~smarter.apps.core.account.models.user_profile.managers`: ``UserProfile.objects``.
- :mod:`~smarter.apps.core.account.models.user_profile.model`: the model itself. Start here.
- :mod:`~smarter.apps.core.account.models.user_profile.querysets`: the permission queries.

Import the names from the package, which exports them all.
"""

from .administrators import user_administers_account
from .image import DEFAULT_PROFILE_IMAGE, profile_image_upload_to
from .language import active_language
from .managers import SmarterBaseModelManager
from .model import UserProfile
from .querysets import SmarterBaseQuerySetWithPermissions

__all__ = [
    "UserProfile",
    "SmarterBaseModelManager",
    "SmarterBaseQuerySetWithPermissions",
    "user_administers_account",
    "active_language",
    "DEFAULT_PROFILE_IMAGE",
    "profile_image_upload_to",
]
