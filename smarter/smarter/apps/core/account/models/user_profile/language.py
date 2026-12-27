"""
The language of the current request, which a new user's profile stores.

Somebody who signs up while the console is in Spanish expects the welcome email in Spanish. By the time that an email is
sent there may be no request to tell the language from, so the sign-up stores the answer of :func:`active_language` as
the new :attr:`~smarter.apps.core.account.models.user_profile.UserProfile.language`.
"""

from django.conf import settings
from django.utils import translation


def active_language() -> str:
    """
    Return the active language, as a code of ``settings.LANGUAGES``.

    During a request, this is the language that Django's ``LocaleMiddleware`` chose for the web console: the language
    cookie's, or else the best match for the browser's ``Accept-Language`` header. A console sign-up stores it as the
    new :attr:`~smarter.apps.core.account.models.user_profile.UserProfile.language`. Outside a request, or for a
    language that isn't in ``settings.LANGUAGES``, it is ``settings.LANGUAGE_CODE``.

    :returns: The language code, e.g. ``en``, ``es`` or ``pt-br``.
    """
    try:
        return translation.get_supported_language_variant(translation.get_language() or settings.LANGUAGE_CODE)
    except LookupError:
        return settings.LANGUAGE_CODE


__all__ = [
    "active_language",
]
