"""
The web console's language, which is remembered for each user.

Django stores the language that a visitor chooses in a cookie, so the choice would be lost on another device or when the
cookies are cleared. Smarter therefore also stores it in the user's profiles.

**How it works**

1. The user menu's Language item posts to :func:`set_language`. It calls Django's own view,
   :func:`django.views.i18n.set_language`, which sets the cookie for ``LANGUAGE_COOKIE_AGE``, one year.
2. :func:`remember_console_language` copies the choice to every profile of the user (:attr:`UserProfile.console_language
   <smarter.apps.core.account.models.UserProfile.console_language>`).
3. When a signed-in user's browser has no language cookie,
   :class:`~smarter.apps.core.account.middleware.console.SmarterLocaleMiddleware` reads the choice with
   :func:`chosen_console_language` and sets the cookie again. Without a choice, Django uses the browser's
   ``Accept-Language`` header.
"""

from django.conf import settings
from django.http import HttpRequest, HttpResponseBase
from django.utils.translation import get_supported_language_variant
from django.views.i18n import LANGUAGE_QUERY_PARAMETER
from django.views.i18n import set_language as django_set_language

from smarter.apps.core.account.models import User, UserProfile
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


def console_language_code(code: str | None) -> str:
    """
    Return the language of the console that corresponds to a language code.

    :param code: A language code, e.g. ``es``, ``es-MX`` or ``pt-BR``, or None.
    :returns: The code in the form of ``settings.LANGUAGES``, e.g. ``pt-br``, or ``""`` if the console doesn't offer the
        language.
    """
    if not code:
        return ""
    # Django's codes are lower case, e.g. pt-br, and its lookup is case-sensitive.
    lower_case_code = code.lower()
    try:
        supported = get_supported_language_variant(lower_case_code)
    except LookupError:
        return ""
    codes = dict(settings.LANGUAGES)
    if supported not in codes:
        return ""
    return supported


def chosen_console_language(user_id: int) -> str:
    """
    Return the language that a user chose in the web console's language menu.

    The result isn't cached, because it is needed only when the browser has no language cookie.

    :param user_id: The id of the Django user.
    :returns: The language's code, or ``""`` if the user hasn't chosen one, or chose one that is no longer offered.
    """
    profiles = UserProfile.objects.filter(user_id=user_id).exclude(console_language="")
    code = profiles.values_list("console_language", flat=True).first()
    if code is None:
        return ""
    return console_language_code(code)


def remember_console_language(user_id: int, code: str) -> None:
    """
    Store a user's choice of language in each of their profiles.

    It also becomes the language of the emails that the user receives (:attr:`UserProfile.language
    <smarter.apps.core.account.models.UserProfile.language>`). The cached profiles are invalidated.

    :param user_id: The id of the Django user.
    :param code: The code of one of the console's languages.
    """
    profiles = UserProfile.objects.filter(user_id=user_id)
    profile_ids = list(profiles.values_list("id", flat=True))
    # an update(), rather than save(), so that no other field of a profile is written back.
    profiles.update(console_language=code, language=code)
    for profile_id in profile_ids:
        UserProfile.get_cached_object(invalidate=True, pk=profile_id)
    logger.info("remembered language %s for user %s, on %s profiles", code, user_id, len(profile_ids))


def set_language(request: HttpRequest) -> HttpResponseBase:
    """
    Set the console's language, and remember it for a signed-in user.

    It is Django's ``set_language`` view, extended by :func:`remember_console_language`.

    :param request: The language menu's form post, with ``language`` and ``next``.
    :returns: Django's response, a redirect to ``next`` with the language cookie.
    """
    response = django_set_language(request)
    if request.method != "POST":
        return response
    code = console_language_code(request.POST.get(LANGUAGE_QUERY_PARAMETER))
    if not code:
        return response
    user = getattr(request, "user", None)
    if not isinstance(user, User):
        return response
    remember_console_language(user.pk, code)
    return response
